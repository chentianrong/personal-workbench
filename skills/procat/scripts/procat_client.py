"""HTTP transport for the local ProCat REST API."""

import http.client
import json
import mimetypes
import os
import re
import shutil
import sys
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
    try:
        target = destination.open("xb")
    except FileExistsError as exc:
        raise ProCatError("destination_exists", "The output file already exists.") from exc
    with target:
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


def platform_directory():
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


def connect(url, data_dir, *, write=False):
    client = HttpClient(url or DEFAULT_URL)
    settings, _ = client.identify()
    actual = directory(settings["data_dir"])
    configured = data_dir or os.environ.get("PERSONAL_WORKBENCH_DATA_DIR")
    if configured and directory(configured) != actual:
        raise ProCatError("workspace_mismatch", "The service points to a different workspace.",
                          details={"actual": str(actual), "expected": str(directory(configured))})
    needs_confirmation = not (url or data_dir) and workspace_needs_confirmation(actual)
    if write and needs_confirmation:
        raise ProCatError("workspace_confirmation_required", "Confirm the workspace before writing.",
                          details={"data_dir": str(actual), "url": client.url})
    return client, settings, needs_confirmation
