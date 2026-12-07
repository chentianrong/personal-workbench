import asyncio
import logging
import socket
import subprocess
import sys
import time
from urllib.request import urlopen

import pytest

from personal_workbench import ValidationError, Workbench
from personal_workbench import api, cli

ORIGIN = "http://127.0.0.1:8765"
PREFIX = "/api/v1"
WRITE = {"X-Workbench-Request": "1"}


@pytest.fixture
def clients(tmp_path):
    from fastapi.testclient import TestClient
    wb = Workbench.open(tmp_path / "工作 区")
    with TestClient(api.create_app(wb), base_url=ORIGIN) as client:
        yield wb, client


def test_python_http_round_trip(clients):
    wb, client = clients
    project = wb.projects.create(name="交付")
    task = wb.tasks.create(title="写入", status="todo", priority="none", project_id=project.id)
    path = f"{PREFIX}/tasks/{task.id}"
    response = client.get(path)
    assert response.json()["title"] == "写入" and response.headers["ETag"] == '"1"'
    assert response.json()["priority"] == "none"
    assert client.patch(path, json={"status": "done"}, headers=WRITE).status_code == 428
    good = {**WRITE, "If-Match": '"1"'}
    assert client.patch(path, json={"priority": None}, headers=good).status_code == 422
    assert client.patch(path, json={"status": "done"}, headers=good).headers["ETag"] == '"2"'
    assert wb.tasks.get(task.id).status == "done"
    assert wb.tasks.get(task.id).priority == "none"
    stale = client.delete(path, headers=good)
    assert stale.status_code == 412
    assert stale.json()["error"]["details"] == {"current_revision": 2}
    assert client.get(PREFIX + "/tasks?status=done&limit=1").json()["next_offset"] is None
    assert client.delete(path, headers={**WRITE, "If-Match": '"2"'}).status_code == 204
    assert client.get(path).status_code == 404
    paths = client.get(PREFIX + "/openapi.json").json()["paths"]
    assert f"{PREFIX}/notes/{{record_id}}/attachments" in paths
    assert PREFIX + "/restores" in paths


def test_task_creation_requires_status_and_priority(clients):
    wb, client = clients
    path = PREFIX + "/tasks"
    payload = {"title": "新任务", "status": "todo", "priority": "low"}
    for field in ("status", "priority"):
        missing = {key: value for key, value in payload.items() if key != field}
        assert client.post(path, json=missing, headers=WRITE).status_code == 422
        with pytest.raises(TypeError):
            wb.tasks.create(**missing)
        for value in (None, "", "invalid"):
            invalid = {**payload, field: value}
            assert client.post(path, json=invalid, headers=WRITE).status_code == 422
            with pytest.raises(ValidationError):
                wb.tasks.create(**invalid)
    assert wb.tasks.list().total == 0
    for body in (payload, {**payload, "due_date": None}):
        response = client.post(path, json=body, headers=WRITE)
        assert response.status_code == 201
        assert {key: response.json()[key] for key in ("status", "priority", "due_date")} == {
            "status": "todo", "priority": "low", "due_date": None,
        }


def test_local_boundary_and_logs(clients, caplog):
    wb, client = clients
    caplog.set_level(logging.INFO, logger="personal_workbench.http")
    payload = {"title": "private-text", "status": "todo", "priority": "low"}
    for headers in ({}, {**WRITE, "Origin": "https://invalid.example"}, {**WRITE, "Host": "invalid.example"}):
        assert client.post(PREFIX + "/tasks", json=payload, headers=headers).status_code == 403
    assert wb.tasks.list().total == 0
    assert client.post(PREFIX + "/tasks", json=payload, headers={**WRITE, "Origin": ORIGIN}).status_code == 201
    assert client.get(PREFIX + "/search?q=private-search").status_code == 200
    assert client.get(PREFIX + "/health").json() == {"status": "ready"}
    assert "POST /api/v1/tasks 201" in caplog.text
    assert "private-text" not in caplog.text and "private-search" not in caplog.text


def test_attachment_and_archive_http(clients, monkeypatch):
    wb, client = clients
    p = wb.projects.create(name="Files")
    note = wb.notes.create(title="Note", project_id=p.id)
    path = f"{PREFIX}/notes/{note.id}/attachments"
    assert client.post(path, json={}, headers=WRITE).status_code == 415
    monkeypatch.setattr(api, "ATTACHMENT_LIMIT", 2)
    monkeypatch.setattr(api, "MULTIPART_OVERHEAD", 0)
    assert client.post(path, content=iter([b"abc", b"de"]), headers={
        **WRITE, "Content-Type": "multipart/form-data; boundary=test",
    }).status_code == 413
    monkeypatch.undo()
    attached = client.post(path, files={"file": ("文件.txt", b"content")}, headers=WRITE)
    assert attached.status_code == 201
    download = client.get(f"{PREFIX}/attachments/{attached.json()['id']}/content")
    assert download.content == b"content"
    assert "%E6%96%87%E4%BB%B6.txt" in download.headers["Content-Disposition"]
    assert download.headers["X-Content-Type-Options"] == "nosniff"
    wb.projects.archive(p.id, expected_revision=p.revision)
    assert client.post(path, files={"file": ("other.txt", b"x")}, headers=WRITE).json()["error"]["code"] == "project_archived"
    backup = client.post(PREFIX + "/backups", headers=WRITE)
    assert backup.status_code == 200
    restored = client.post(PREFIX + "/restores", files={"file": ("backup.zip", backup.content)}, headers=WRITE)
    assert restored.status_code == 201
    copy = Workbench.open(restored.json()["data_dir"])
    assert copy.notes.get(note.id) == note
    assert copy.attachments.list("note", note.id).items[0].sha256 == attached.json()["sha256"]
    assert not list(wb._storage.temp.iterdir())


def test_static_and_cli(tmp_path, clients, monkeypatch, capsys):
    _, client = clients
    docs = client.get("/docs")
    assert docs.status_code == 200 and "X-Workbench-Request" in docs.text
    assert client.get("/docs-assets/swagger-ui.css").status_code == 200
    assert client.get("/assets/unknown.js").status_code == 404
    assert client.get(PREFIX + "/unknown").status_code == 404
    workspace = tmp_path / "命令 行"
    assert cli.main(["status", "--data-dir", str(workspace)]) == 0
    assert "schema_version" in capsys.readouterr().out
    with socket.socket() as occupied:
        occupied.bind(("127.0.0.1", 0))
        occupied.listen()
        assert cli.main(["serve", "--foreground", "--port", str(occupied.getsockname()[1]), "--no-open"]) == 1
    assert "Try: personal-workbench serve --port" in capsys.readouterr().err

    with socket.socket() as chosen:
        chosen.bind(("127.0.0.1", 0))
        port = chosen.getsockname()[1]
    args = ["serve", "--foreground", "--port", str(port), "--data-dir", str(workspace)]
    url = f"http://127.0.0.1:{port}"
    with subprocess.Popen([sys.executable, "-c", "from personal_workbench.cli import main; raise SystemExit(main())", *args, "--no-open"],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as server:
        try:
            until = time.monotonic() + 10
            while time.monotonic() < until:
                try:
                    with urlopen(url + PREFIX + "/health", timeout=1) as response:
                        assert response.status == 200
                    break
                except OSError:
                    if server.poll() is not None:
                        pytest.fail(server.stderr.read().decode("utf-8", "replace"))
                    time.sleep(0.05)
            else:
                pytest.fail("Server never became ready")
            assert server.stdout.readline().decode().strip() == url
        finally:
            server.terminate()
            server.wait(10)


def test_launch_opens_browser_after_server_ready(tmp_path, monkeypatch, capsys):
    from threading import Event

    opened = Event()
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    result = []

    def open_browser(url):
        with urlopen(url + PREFIX + "/health", timeout=3) as response:
            result.append(response.status)
        opened.set()

    monkeypatch.setattr(cli.webbrowser, "open", open_browser)
    import uvicorn
    original = uvicorn.Server.serve

    async def stop_after_open(server, *args, **kwargs):
        serve = asyncio.create_task(original(server, *args, **kwargs))
        try:
            assert await asyncio.to_thread(opened.wait, 5)
        finally:
            server.should_exit = True
            await serve

    monkeypatch.setattr(uvicorn.Server, "serve", stop_after_open)
    assert cli.main(["serve", "--foreground", "--port", str(port), "--data-dir", str(tmp_path)]) == 0
    assert result == [200]
    assert f"http://127.0.0.1:{port}" in capsys.readouterr().out


def test_cancelled_download_closes_stream():
    from io import BytesIO

    stream = BytesIO(b"archive payload")
    response = api.stream_attachment(stream, "backup.zip", 15)
    scope = {"type": "http", "asgi": {"spec_version": "2.4"}}

    async def disconnected():
        return {"type": "http.disconnect"}

    async def send(message):
        if message["type"] == "http.response.body":
            raise BrokenPipeError

    async def run():
        from starlette.requests import ClientDisconnect
        with pytest.raises(ClientDisconnect):
            await response(scope, disconnected, send)

    asyncio.run(run())
    assert stream.closed


def test_restore_body_limit(clients, monkeypatch):
    from personal_workbench import archives

    wb, client = clients
    monkeypatch.setattr(archives, "COMPRESSED_LIMIT", 10)
    monkeypatch.setattr(api, "MULTIPART_OVERHEAD", 0)
    response = client.post(PREFIX + "/restores", content=iter([b"12", b"345678901"]),
                           headers={**WRITE, "Content-Type": "multipart/form-data; boundary=test"})
    assert response.status_code == 413
    assert not (wb.data_dir.parent / "personal-workbench-restores").exists()
