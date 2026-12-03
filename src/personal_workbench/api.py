import logging
import re
import shutil
from datetime import date
from importlib.resources import files
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryFile, TemporaryDirectory
from time import perf_counter
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, FastAPI, Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers, UploadFile
from starlette.exceptions import HTTPException
from starlette.staticfiles import StaticFiles

from . import Workbench
from .archives import build_archive
from .errors import UploadTooLarge, ValidationError, WorkbenchError
from .library import ATTACHMENT_LIMIT, CHUNK
from .models import Attachment, Entry, Page, Priority, Project, SearchKind, SearchResult, Settings, Status, Tag, Task, View
from .storage import Storage

log = logging.getLogger("personal_workbench.http")
MULTIPART_OVERHEAD = 1024 * 1024


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProjectCreate(Input):
    name: str
    description: str = ''


class ProjectPatch(Input):
    name: str | None = None
    description: str | None = None


class TaskCreate(Input):
    title: str
    description: str = ''
    status: Status = 'todo'
    priority: Priority = 'none'
    project_id: str | None = None
    due_date: date | None = None


class TaskPatch(Input):
    title: str | None = None
    description: str | None = None
    status: Status | None = None
    priority: Priority | None = None
    project_id: str | None = None
    due_date: date | None = None


class NoteCreate(Input):
    title: str
    body: str = ''
    project_id: str | None = None
    tag_ids: list[str] = Field(default_factory=list)


class NotePatch(Input):
    title: str | None = None
    body: str | None = None
    project_id: str | None = None
    tag_ids: list[str] | None = None


class BookmarkCreate(Input):
    title: str
    url: str
    body: str = ''
    project_id: str | None = None
    tag_ids: list[str] = Field(default_factory=list)


class BookmarkPatch(Input):
    title: str | None = None
    url: str | None = None
    body: str | None = None
    project_id: str | None = None
    tag_ids: list[str] | None = None


class TagCreate(Input):
    name: str


class TagPatch(Input):
    name: str | None = None


class PageQuery(Input):
    offset: int = Field(0, ge=0, le=2**63 - 1)
    limit: int = Field(50, ge=1, le=200)


class SortedQuery(PageQuery):
    sort: str = "updated_at"
    direction: str = "desc"


class ProjectQuery(SortedQuery):
    include_archived: bool = False
    archived: bool | None = None


class TaskQuery(SortedQuery):
    view: View = 'all'
    project_id: str | None = None
    status: Status | None = None
    priority: Priority | None = None
    due_from: date | None = None
    due_to: date | None = None
    include_archived: bool = False


class EntryQuery(SortedQuery):
    project_id: str | None = None
    tag_id: str | None = None
    unassigned: bool = False
    include_archived: bool = False


class SearchQuery(PageQuery):
    q: str
    kind: SearchKind | None = None
    project_id: str | None = None
    tag_id: str | None = None
    include_archived: bool = False


class SettingsPatch(Input):
    timezone: str | None = None


def expected_version(if_match: Annotated[str | None, Header()] = None):
    if if_match is None:
        raise WorkbenchError("revision_required", "Send the current revision in If-Match.", 428)
    if not re.fullmatch(r'"[1-9][0-9]{0,18}"', if_match):
        raise ValidationError("invalid_revision", "Expected a quoted revision in If-Match.")
    return int(if_match[1:-1])


Expected = Annotated[int, Depends(expected_version)]


def tagged(response, model):
    response.headers["ETag"] = f'"{model.revision}"'
    return model


def error_for(exc):
    value = {"code": exc.code, "message": str(exc)}
    if exc.details:
        value["details"] = exc.details
    return JSONResponse({"error": value}, status_code=exc.status)


class LocalRequests:
    def __init__(self, app, port, workspace_id):
        self.app = app
        self.workspace_id = workspace_id
        self.hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if port == 80:
            self.hosts.update(("localhost", "127.0.0.1"))

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        host = headers.get("host", "").lower()
        origin = headers.get("origin")
        method = scope["method"]
        state = scope.setdefault("state", {})
        start = perf_counter()
        status = 500
        received = 0
        path = scope["path"]
        bound = path.startswith("/api/v1/workspaces/")
        matched = True
        if bound:
            target, separator, operation = path.removeprefix("/api/v1/workspaces/").partition("/")
            matched = target == self.workspace_id and bool(separator)
            path = "/api/v1/" + operation
        limit = self.limit(path, method)

        async def receive_limited():
            nonlocal received
            event = await receive()
            received += len(event.get("body", b""))
            if limit is not None and received > limit:
                raise UploadTooLarge()
            return event

        async def record(event):
            nonlocal status
            if event["type"] == "http.response.start":
                status = event["status"]
            await send(event)

        try:
            if (len(headers.getlist("host")) != 1 or host not in self.hosts
                    or len(headers.getlist("origin")) > 1
                    or origin is not None and origin != f"http://{host}"):
                response = error_for(WorkbenchError("invalid_origin", "Only local same-origin requests are accepted.", 403))
            elif method not in ("GET", "HEAD", "OPTIONS") and headers.getlist("x-workbench-request") != ["1"]:
                response = error_for(WorkbenchError("request_header_required", "Send X-Workbench-Request: 1.", 403))
            elif not matched:
                response = error_for(WorkbenchError(
                    "workspace_mismatch", "The service belongs to a different workspace.", 409,
                ))
            elif limit is not None and headers.get("content-length", "").isdigit() and (
                len(headers["content-length"]) > 20 or int(headers["content-length"]) > limit
            ):
                response = error_for(UploadTooLarge())
            else:
                if bound:
                    scope = {**scope, "path": path, "raw_path": path.encode("utf-8")}
                return await self.app(scope, receive_limited, record)
            await response(scope, receive, record)
        finally:
            route = scope.get("route")
            log.info("%s %s %s %.1fms", method, getattr(route, "path", state.get("route", "<unmatched>")),
                     status, (perf_counter() - start) * 1000)

    @staticmethod
    def limit(path, method):
        if method == "POST" and path.rstrip("/").endswith("/attachments"):
            return ATTACHMENT_LIMIT + MULTIPART_OVERHEAD
        if method == "POST" and path.rstrip("/") == "/api/v1/restores":
            from .archives import COMPRESSED_LIMIT
            return COMPRESSED_LIMIT + MULTIPART_OVERHEAD
        return None


def stream_attachment(stream, filename, size=None):
    def chunks():
        with stream:
            while block := stream.read(CHUNK):
                yield block

    headers = {
        "Content-Disposition": "attachment; filename*=UTF-8''" + quote(filename, safe=""),
        "X-Content-Type-Options": "nosniff",
    }
    if size is not None:
        headers["Content-Length"] = str(size)

    class ManagedStream(StreamingResponse):
        async def __call__(self, scope, receive, send):
            try:
                await super().__call__(scope, receive, send)
            finally:
                stream.close()

    return ManagedStream(chunks(), media_type="application/octet-stream", headers=headers)


MULTIPART_SCHEMA = {"requestBody": {"required": True, "content": {
    "multipart/form-data": {"schema": {"type": "object", "required": ["file"],
                                      "properties": {"file": {"type": "string", "format": "binary"}}}}
}}}


async def from_upload(request, callback):
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "multipart/form-data":
        raise WorkbenchError("invalid_content_type", "Use multipart/form-data with a file field.", 415)
    async with request.form(max_files=1, max_fields=0) as form:
        upload = form.get("file")
        if not isinstance(upload, UploadFile):
            raise ValidationError("invalid_file", "Provide a file field.")
        return await run_in_threadpool(callback, upload)


def create_app(wb: Workbench, *, port: int = 8765, shutdown=None) -> FastAPI:
    app = FastAPI(title="ProCat", version=version("personal-workbench"), docs_url=None, redoc_url=None,
                  openapi_url="/api/v1/openapi.json")
    app.add_middleware(LocalRequests, port=port, workspace_id=wb.id)
    router = APIRouter(prefix="/api/v1")
    assets = files("personal_workbench").joinpath("static")

    @app.exception_handler(WorkbenchError)
    async def workbench_error(_request, exc):
        if exc.status >= 500 and exc.status != 503:
            log.error("Workbench error %s", exc.code)
        return error_for(exc)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request, exc):
        fields = [{"field": ".".join(map(str, item["loc"][1:])), "type": item["type"]}
                  for item in exc.errors()]
        return error_for(ValidationError("validation_error", "Request fields are invalid.", fields=fields))

    @app.exception_handler(HTTPException)
    async def http_error(_request, exc):
        code = "not_found" if exc.status_code == 404 else "http_error"
        return error_for(WorkbenchError(code, str(exc.detail), exc.status_code))

    @app.exception_handler(OSError)
    async def os_error(_request, exc):
        from errno import ENOSPC
        code = "insufficient_space" if exc.errno == ENOSPC else "storage_error"
        log.error("Workspace I/O error %s (%s)", code, exc.errno)
        return error_for(WorkbenchError(code, "Unable to complete a workspace file operation."))

    @router.get("/health")
    def health():
        return {"status": "ready"}

    @router.get("/workspace")
    def workspace():
        return {"id": wb.id, "data_dir": str(wb.data_dir)}

    if shutdown is not None:
        @router.post("/workspace/stop", status_code=202, include_in_schema=False)
        async def stop_workspace():
            return JSONResponse({"status": "stopping"}, status_code=202, background=BackgroundTask(shutdown))

    @router.get("/settings", response_model=Settings)
    def settings(response: Response):
        return tagged(response, wb.settings.get())

    @router.patch("/settings", response_model=Settings)
    def set_settings(body: SettingsPatch, response: Response, expected: Expected):
        return tagged(response, wb.settings.update(expected_revision=expected, **body.model_dump(exclude_unset=True)))

    @router.get("/projects", response_model=Page[Project])
    def list_projects(filters: Annotated[ProjectQuery, Query()]):
        return wb.projects.list(**filters.model_dump())

    @router.post("/projects", status_code=201, response_model=Project)
    def create_project(body: ProjectCreate, response: Response):
        return tagged(response, wb.projects.create(**body.model_dump()))

    @router.get("/projects/{record_id}", response_model=Project)
    def get_project(record_id: str, response: Response):
        return tagged(response, wb.projects.get(record_id))

    @router.patch("/projects/{record_id}", response_model=Project)
    def update_project(record_id: str, body: ProjectPatch, response: Response, expected: Expected):
        return tagged(response, wb.projects.update(record_id, expected_revision=expected,
                                                **body.model_dump(exclude_unset=True)))

    @router.delete("/projects/{record_id}", status_code=204)
    def delete_project(record_id: str, expected: Expected):
        wb.projects.delete(record_id, expected_revision=expected)

    @router.get("/tasks", response_model=Page[Task])
    def list_tasks(filters: Annotated[TaskQuery, Query()]):
        return wb.tasks.list(**filters.model_dump())

    @router.post("/tasks", status_code=201, response_model=Task)
    def create_task(body: TaskCreate, response: Response):
        return tagged(response, wb.tasks.create(**body.model_dump()))

    @router.get("/tasks/{record_id}", response_model=Task)
    def get_task(record_id: str, response: Response):
        return tagged(response, wb.tasks.get(record_id))

    @router.patch("/tasks/{record_id}", response_model=Task)
    def update_task(record_id: str, body: TaskPatch, response: Response, expected: Expected):
        return tagged(response, wb.tasks.update(record_id, expected_revision=expected,
                                                **body.model_dump(exclude_unset=True)))

    @router.delete("/tasks/{record_id}", status_code=204)
    def delete_task(record_id: str, expected: Expected):
        wb.tasks.delete(record_id, expected_revision=expected)

    @router.get("/notes", response_model=Page[Entry])
    def list_notes(filters: Annotated[EntryQuery, Query()]):
        return wb.notes.list(**filters.model_dump())

    @router.post("/notes", status_code=201, response_model=Entry)
    def create_note(body: NoteCreate, response: Response):
        return tagged(response, wb.notes.create(**body.model_dump()))

    @router.get("/notes/{record_id}", response_model=Entry)
    def get_note(record_id: str, response: Response):
        return tagged(response, wb.notes.get(record_id))

    @router.patch("/notes/{record_id}", response_model=Entry)
    def update_note(record_id: str, body: NotePatch, response: Response, expected: Expected):
        return tagged(response, wb.notes.update(record_id, expected_revision=expected,
                                                **body.model_dump(exclude_unset=True)))

    @router.delete("/notes/{record_id}", status_code=204)
    def delete_note(record_id: str, expected: Expected):
        wb.notes.delete(record_id, expected_revision=expected)

    @router.get("/bookmarks", response_model=Page[Entry])
    def list_bookmarks(filters: Annotated[EntryQuery, Query()]):
        return wb.bookmarks.list(**filters.model_dump())

    @router.post("/bookmarks", status_code=201, response_model=Entry)
    def create_bookmark(body: BookmarkCreate, response: Response):
        return tagged(response, wb.bookmarks.create(**body.model_dump()))

    @router.get("/bookmarks/{record_id}", response_model=Entry)
    def get_bookmark(record_id: str, response: Response):
        return tagged(response, wb.bookmarks.get(record_id))

    @router.patch("/bookmarks/{record_id}", response_model=Entry)
    def update_bookmark(record_id: str, body: BookmarkPatch, response: Response, expected: Expected):
        return tagged(response, wb.bookmarks.update(record_id, expected_revision=expected,
                                                **body.model_dump(exclude_unset=True)))

    @router.delete("/bookmarks/{record_id}", status_code=204)
    def delete_bookmark(record_id: str, expected: Expected):
        wb.bookmarks.delete(record_id, expected_revision=expected)

    @router.get("/tags", response_model=Page[Tag])
    def list_tags(filters: Annotated[SortedQuery, Query()]):
        return wb.tags.list(**filters.model_dump())

    @router.post("/tags", status_code=201, response_model=Tag)
    def create_tag(body: TagCreate, response: Response):
        return tagged(response, wb.tags.create(**body.model_dump()))

    @router.get("/tags/{record_id}", response_model=Tag)
    def get_tag(record_id: str, response: Response):
        return tagged(response, wb.tags.get(record_id))

    @router.patch("/tags/{record_id}", response_model=Tag)
    def update_tag(record_id: str, body: TagPatch, response: Response, expected: Expected):
        return tagged(response, wb.tags.update(record_id, expected_revision=expected,
                                                **body.model_dump(exclude_unset=True)))

    @router.delete("/tags/{record_id}", status_code=204)
    def delete_tag(record_id: str, expected: Expected):
        wb.tags.delete(record_id, expected_revision=expected)

    @router.post("/projects/{record_id}/archive", response_model=Project)
    def archive_project(record_id: str, response: Response, expected: Expected):
        return tagged(response, wb.projects.archive(record_id, expected_revision=expected))

    @router.post("/projects/{record_id}/restore", response_model=Project)
    def restore_project(record_id: str, response: Response, expected: Expected):
        return tagged(response, wb.projects.restore(record_id, expected_revision=expected))

    @router.get("/search", response_model=Page[SearchResult])
    def search(filters: Annotated[SearchQuery, Query()]):
        values = filters.model_dump()
        return wb.search(values.pop("q"), **values)

    def entry_attachments(prefix, kind):
        path = f"/{prefix}/{{record_id}}/attachments"

        @router.get(path, response_model=Page[Attachment], operation_id=f"list_{kind}_attachments")
        def list_attachments(record_id: str, filters: Annotated[PageQuery, Query()]):
            return wb.attachments.list(kind, record_id, **filters.model_dump())

        @router.post(path, status_code=201, response_model=Attachment,
                     operation_id=f"upload_{kind}_attachment", openapi_extra=MULTIPART_SCHEMA)
        async def upload_attachment(record_id: str, request: Request):
            return await from_upload(request, lambda upload: wb.attachments.upload(
                kind, record_id, upload.file, filename=upload.filename, media_type=upload.content_type,
            ))

    entry_attachments("notes", "note")
    entry_attachments("bookmarks", "bookmark")

    @router.get("/attachments/{record_id}", response_model=Attachment)
    def get_attachment(record_id: str):
        return wb.attachments.get(record_id)

    @router.get("/attachments/{record_id}/content", response_class=StreamingResponse)
    def download_attachment(record_id: str):
        meta, stream = wb.attachments.download(record_id)
        return stream_attachment(stream, meta.filename, meta.size_bytes)

    @router.delete("/attachments/{record_id}", status_code=204)
    def delete_attachment(record_id: str):
        wb.attachments.delete(record_id)

    @router.post("/backups", response_class=StreamingResponse)
    def download_backup():
        with TemporaryDirectory(dir=wb._storage.temp) as staging:
            archive = Path(staging) / "backup.zip"
            build_archive(wb._storage, archive)
            stream = TemporaryFile(dir=wb._storage.temp)
            try:
                with archive.open("rb") as source:
                    shutil.copyfileobj(source, stream, CHUNK)
                size = stream.tell()
                stream.seek(0)
                return stream_attachment(stream, "procat-backup.zip", size)
            except BaseException:
                stream.close()
                raise

    @router.post("/restores", status_code=201, openapi_extra=MULTIPART_SCHEMA)
    async def upload_restore(request: Request):
        destination = wb.data_dir.parent / "personal-workbench-restores"
        result = await from_upload(request, lambda upload: Workbench.restore(upload.file, into=destination))
        return {"data_dir": str(result), "id": Storage(result).metadata()[0]}

    app.include_router(router)

    @app.get("/docs", include_in_schema=False, response_class=HTMLResponse)
    def docs():
        return """<!doctype html><html lang="en"><head><meta charset="utf-8">
        <meta name="viewport" content="width=device-width, initial-scale=1"><title>ProCat API</title>
        <link rel="stylesheet" href="/docs-assets/swagger-ui.css"></head>
        <body><div id="swagger-ui"></div><script src="/docs-assets/swagger-ui-bundle.js"></script>
        <script>SwaggerUIBundle({url: "/api/v1/openapi.json", dom_id: "#swagger-ui",
          validatorUrl: null, requestInterceptor: request => {
            if (!["GET", "HEAD", "OPTIONS"].includes((request.method || "GET").toUpperCase())) {
              request.headers["X-Workbench-Request"] = "1";
            }
            return request;
          }});</script></body></html>"""

    app.mount("/docs-assets", StaticFiles(directory=str(assets.joinpath("docs")), check_dir=False))
    app.mount("/assets", StaticFiles(directory=str(assets.joinpath("assets")), check_dir=False))
    app.mount("/brand", StaticFiles(directory=str(assets.joinpath("brand")), check_dir=False))

    @app.get("/", include_in_schema=False)
    @app.get("/tasks", include_in_schema=False)
    @app.get("/projects", include_in_schema=False)
    @app.get("/projects/{project_id}", include_in_schema=False)
    @app.get("/library", include_in_schema=False)
    @app.get("/archive", include_in_schema=False)
    @app.get("/search", include_in_schema=False)
    @app.get("/settings", include_in_schema=False)
    def page(project_id: str | None = None):
        index = assets.joinpath("index.html")
        if not index.is_file():
            raise WorkbenchError("web_assets_missing", "Build the Web assets before starting the application.", 503)
        return FileResponse(str(index))

    return app
