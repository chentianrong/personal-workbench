"""Local ProCat HTTP and SDK transports."""

import http.client
import json
import mimetypes
import os
import re
import shutil
import sys
from datetime import date
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from uuid import uuid4


DEFAULT_URL = "http://127.0.0.1:8765"
PREFIX = "/api/v1"
DATABASE = "workbench.sqlite3"
RESOURCES = ("projects", "tasks", "notes", "bookmarks", "tags")


class ProCatError(Exception):
    def __init__(self, code, message, *, details=None):
        super().__init__(message)
        self.code = code
        self.details = details

    def as_dict(self):
        error = {"code": self.code, "message": str(self)}
        if self.details is not None:
            error["details"] = self.details
        return error


def directory(path):
    return Path(path).expanduser().resolve()


def write_file(source, destination, *, size=None):
    destination = directory(destination)
    if destination.exists():
        raise ProCatError("destination_exists", "The output file already exists.")
    with destination.open("xb") as target:
        try:
            shutil.copyfileobj(source, target, length=1024 * 1024)
            if size is not None and target.tell() != size:
                raise ProCatError("incomplete_download", "The file transfer ended early.")
            target.flush()
        except BaseException:
            target.close()
            destination.unlink()
            raise
    return {"path": str(destination)}


def save_response(response, destination):
    length = response.getheader("Content-Length")
    return write_file(response, destination, size=int(length) if length is not None else None)


class HttpClient:
    mode = "http"

    def __init__(self, url):
        try:
            parts = urlsplit(url)
            port = parts.port or 80
        except ValueError as exc:
            raise ProCatError("invalid_url", "Enter a valid ProCat loopback URL.") from exc
        if (parts.scheme != "http" or not re.fullmatch(r"(127\.0\.0\.1|localhost)(:[0-9]+)?", parts.netloc)
                or parts.path not in ("", "/") or parts.query or parts.fragment or parts.port == 0):
            raise ProCatError("invalid_url", "Use http://127.0.0.1:PORT or http://localhost:PORT.")
        self.port = port
        self.url = f"http://127.0.0.1:{port}"
        self.paths = None
        self.expected_dir = None

    def request(self, method, path, *, query=None, body=None, revision=None, source=None, destination=None):
        endpoint = PREFIX + path
        if self.paths is not None:
            route = re.sub(r"/[0-9a-f-]{36}(?=/|$)", "/{record_id}", endpoint)
            if method.lower() not in self.paths.get(route, {}):
                raise ProCatError("unsupported_operation", f"{method} {route} is missing in OpenAPI.")
        if method != "GET" and self.expected_dir is not None:
            current, _ = self.request("GET", "/settings")
            if directory(current["data_dir"]) != self.expected_dir:
                raise ProCatError("workspace_mismatch", "The service now points to a different workspace.")
        headers = {}
        if method != "GET":
            headers["X-Workbench-Request"] = "1"
        if revision is not None:
            headers["If-Match"] = revision
        if body is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        if query:
            values = {key: str(value).lower() if isinstance(value, bool) else value
                      for key, value in query.items() if value is not None}
            endpoint += "?" + urlencode(values)
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=120 if source or destination else 10)
        try:
            try:
                connection.connect()
            except OSError as exc:
                raise ProCatError("service_unavailable", f"Cannot connect to {self.url}.") from exc
            if source is not None:
                self.send_file(connection, method, endpoint, headers, source)
            else:
                connection.request(method, endpoint, body=body, headers=headers)
            with connection.getresponse() as response:
                if not 200 <= response.status < 300:
                    try:
                        error = json.loads(response.read())["error"]
                    except (ValueError, KeyError, TypeError):
                        error = {}
                    raise ProCatError(error.get("code", "http_error"),
                                      error.get("message", f"HTTP {response.status}"),
                                      details=error.get("details"))
                if destination is not None:
                    return save_response(response, destination), None
                payload = None if response.status == 204 else json.load(response)
                return payload, response.getheader("ETag")
        except (TimeoutError, ConnectionError, http.client.HTTPException, json.JSONDecodeError) as exc:
            code = "request_failed" if method == "GET" else "result_unknown"
            raise ProCatError(code, f"Unable to read a complete response for {method} {path}.") from exc
        finally:
            connection.close()

    @staticmethod
    def send_file(connection, method, endpoint, headers, source):
        with source.open("rb") as stream:
            size = os.fstat(stream.fileno()).st_size
            boundary = uuid4().hex
            filename = source.name.replace("\\", "%5C").replace('"', "%22").replace("\r", "%0D").replace("\n", "%0A")
            media_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
            start = (
                f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
                f"Content-Type: {media_type}\r\n\r\n"
            ).encode("utf-8")
            end = f"\r\n--{boundary}--\r\n".encode("ascii")
            connection.putrequest(method, endpoint)
            for key, value in headers.items():
                connection.putheader(key, value)
            connection.putheader("Content-Type", f"multipart/form-data; boundary={boundary}")
            connection.putheader("Content-Length", str(len(start) + size + len(end)))
            connection.endheaders()
            connection.send(start)
            while size:
                block = stream.read(min(size, 1024 * 1024))
                if not block:
                    raise ProCatError("result_unknown", "The input file changed during upload.")
                connection.send(block)
                size -= len(block)
            connection.send(end)

    def identify(self):
        health, _ = self.request("GET", "/health")
        settings, token = self.request("GET", "/settings")
        contract, _ = self.request("GET", "/openapi.json")
        if (not isinstance(health, dict) or health.get("status") != "ready" or not isinstance(settings, dict)
                or not isinstance(contract, dict) or contract.get("info", {}).get("title") != "ProCat"
                or not isinstance(contract.get("paths"), dict)
                or not all(key in settings for key in ("data_dir", "timezone", "today", "revision"))):
            raise ProCatError("unexpected_service", f"{self.url} did not identify as ProCat.")
        self.paths = contract["paths"]
        self.expected_dir = directory(settings["data_dir"])
        return settings, token


def load_sdk():
    try:
        from personal_workbench import Workbench, WorkbenchError
    except ImportError as exc:
        raise ProCatError("sdk_unavailable", "Use a Python interpreter with personal-workbench installed.") from exc
    return Workbench, WorkbenchError


def sdk_error(error):
    return ProCatError(error.code, str(error), details=getattr(error, "details", None))


class SdkClient:
    mode = "sdk"
    url = None

    def __init__(self, path):
        if not (path / DATABASE).is_file():
            raise ProCatError("workspace_missing", f"No existing ProCat database at {path}.")
        workbench, self.error_type = load_sdk()
        try:
            self.workbench = workbench.open(path)
        except self.error_type as exc:
            raise sdk_error(exc) from exc

    def request(self, method, path, *, query=None, body=None, revision=None, source=None, destination=None):
        kwargs = dict(query or body or {})
        if path == "/tasks" or path.startswith("/tasks/"):
            for field in ("due_date", "due_from", "due_to"):
                if isinstance(kwargs.get(field), str):
                    kwargs[field] = date.fromisoformat(kwargs[field])
        if revision is not None:
            kwargs["expected_revision"] = int(revision.strip('"'))
        try:
            result = self.dispatch(method, path.strip("/").split("/"), kwargs, source, destination)
        except self.error_type as exc:
            raise sdk_error(exc) from exc
        if hasattr(result, "model_dump"):
            result = result.model_dump(mode="json")
        token = f'"{result["revision"]}"' if isinstance(result, dict) and "revision" in result else None
        return result, token

    def dispatch(self, method, parts, kwargs, source, destination):
        wb = self.workbench
        resource, *tail = parts
        if resource == "settings":
            return wb.settings.get() if method == "GET" else wb.settings.update(**kwargs)
        if resource == "search":
            return wb.search(kwargs.pop("q"), **kwargs)
        if resource == "backups":
            destination = directory(destination)
            if destination.exists():
                raise ProCatError("destination_exists", "The output file already exists.")
            return {"path": str(wb.backup(destination))}
        if resource == "attachments":
            attachment_id = tail[0]
            if method == "DELETE":
                return wb.attachments.delete(attachment_id)
            if destination is not None:
                meta, stream = wb.attachments.download(attachment_id)
                with stream:
                    return write_file(stream, destination, size=meta.size_bytes)
            return wb.attachments.get(attachment_id)
        if len(tail) == 2:
            record_id, action = tail
            if action == "attachments":
                kind = {"notes": "note", "bookmarks": "bookmark"}[resource]
                if source is not None:
                    with source.open("rb") as stream:
                        return wb.attachments.upload(kind, record_id, stream, filename=source.name,
                                                     media_type=mimetypes.guess_type(source.name)[0])
                return wb.attachments.list(kind, record_id, **kwargs)
            return getattr(wb.projects, action)(record_id, **kwargs)
        collection = getattr(wb, resource)
        if not tail:
            return collection.list(**kwargs) if method == "GET" else collection.create(**kwargs)
        action = {"GET": "get", "PATCH": "update", "DELETE": "delete"}[method]
        return getattr(collection, action)(tail[0], **kwargs)


def platform_directory():
    try:
        from platformdirs import user_data_path
        return directory(user_data_path("personal-workbench", appauthor=False))
    except ImportError:
        if sys.platform == "win32":
            base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        elif sys.platform == "darwin":
            base = Path.home() / "Library" / "Application Support"
        else:
            base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
        return directory(base / "personal-workbench")


def preview_workspace(path):
    return any(re.search(r"(^|[-_. ])(preview|test|demo|sandbox|pytest)([-_. ]|$)", part.casefold())
               for part in path.parts[1:])


def workspace_needs_confirmation(path):
    default = platform_directory()
    return preview_workspace(path) or (path != default and (default / DATABASE).is_file())


def connect(url, data_dir, offline, *, write=False):
    explicit_path = directory(data_dir) if data_dir else None
    configured = os.environ.get("PERSONAL_WORKBENCH_DATA_DIR")
    preferred = explicit_path or (directory(configured) if configured else None)
    client = None
    if not offline:
        client = HttpClient(url or DEFAULT_URL)
        try:
            settings, token = client.identify()
        except ProCatError as exc:
            if url or (exc.code != "service_unavailable" and explicit_path is None):
                raise
            client = None
        else:
            actual = directory(settings["data_dir"])
            if preferred is not None and preferred != actual:
                if url:
                    raise ProCatError("workspace_mismatch", f"The service points to {actual}, expected {preferred}.")
                client = None
            elif write and not (url or explicit_path) and (
                preview_workspace(actual) if preferred else workspace_needs_confirmation(actual)
            ):
                raise ProCatError("workspace_confirmation_required", f"Confirm the workspace at {actual}.")
    if client is None:
        path = preferred or platform_directory()
        if write and not explicit_path and preview_workspace(path):
            raise ProCatError("workspace_confirmation_required", f"Confirm the preview or test workspace at {path}.")
        client = SdkClient(path)
        settings, token = client.request("GET", "/settings")
    return client, settings, token


def sdk_restore(source, parent):
    workbench, error_type = load_sdk()
    try:
        return workbench.restore(source, into=parent)
    except error_type as exc:
        raise sdk_error(exc) from exc
