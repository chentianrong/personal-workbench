"""HTTP transport for the local ProCat REST API."""

import http.client
import json
import mimetypes
import os
import re
import shutil
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from uuid import uuid4


PREFIX = "/api/v1"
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
    def __init__(self, url, *, timeout=10):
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
        self.workspace_id = None
        self.timeout = timeout

    def request(self, method, path, *, query=None, body=None, revision=None, source=None, destination=None):
        scope = f"/workspaces/{self.workspace_id}" if self.workspace_id else ""
        endpoint = PREFIX + scope + path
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
        connection = http.client.HTTPConnection("127.0.0.1", self.port,
                                                timeout=120 if source or destination else self.timeout)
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
