"""Verify an installed wheel and exchange a real backup fixture between hosts."""
import hashlib
import json
import os
import signal
import socket
import subprocess
import sys
import sysconfig
import time
from contextlib import contextmanager
from datetime import date, timedelta
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import Request, urlopen
from zipfile import ZipFile

from personal_workbench import Workbench

BODY = "原始附件\n".encode("utf-8")
WRITE = {"X-Workbench-Request": "1", "Content-Type": "application/json"}
CLI = Path(sysconfig.get_path("scripts")) / ("personal-workbench.exe" if os.name == "nt" else "personal-workbench")
PROCAT = CLI.with_name("procat.exe" if os.name == "nt" else "procat")


def command(*args, env=None):
    return subprocess.run([str(CLI), *map(str, args)], env=env, check=True, capture_output=True, encoding="utf-8")


def request(url, path, *, payload=None):
    body = None if payload is None else json.dumps(payload).encode()
    with urlopen(Request(url + path, data=body, headers=WRITE if body else {}), timeout=5) as response:
        return response.read()


@contextmanager
def serve(path):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    args = ["serve", "--foreground", "--no-open", "--data-dir", str(path), "--port", str(port)]
    with subprocess.Popen([sys.executable, "-m", "personal_workbench", *args], stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, encoding="utf-8", errors="replace") as server:
        try:
            for _ in range(100):
                try:
                    if json.loads(request(url, "/api/v1/health")) == {"status": "ready"}:
                        break
                except OSError:
                    if server.poll() is not None:
                        raise RuntimeError(server.stderr.read()) from None
                time.sleep(0.05)
            else:
                raise RuntimeError("Workbench did not start.")
            conflict = subprocess.run([str(CLI), *args], capture_output=True, timeout=10)
            assert conflict.returncode != 0 and b"Try: personal-workbench serve --port" in conflict.stderr
            yield url
        finally:
            server.terminate()
            server.wait(timeout=10)


def exercise():
    with TemporaryDirectory() as temp:
        parent = Path(temp)
        env = dict(os.environ, PERSONAL_WORKBENCH_DATA_DIR=str(parent / "默认 目录"),
                   PROCAT_STATE_DIR=str(parent / "index"), PYTHONIOENCODING="utf-8")
        default = json.loads(command("status", env=env).stdout)
        assert Path(default["data_dir"]) == (parent / "默认 目录").resolve()
        directory = parent / "独立 工作台"
        with serve(directory) as url:
            html = request(url, "/").decode("utf-8")
            assert "ProCat" in html
            from re import findall
            for path in findall(r'(?:src|href)="(/(?:assets|brand)/[^"]+)"', html):
                assert request(url, path)
            assert b"ProCat API" in request(url, "/docs")
            assert len(request(url, "/docs-assets/swagger-ui-bundle.js")) > 100_000
            record = json.loads(request(url, "/api/v1/tasks", payload={
                "title": "核对目录", "status": "todo", "priority": "low",
            }))
            assert Workbench.open(directory).tasks.get(record["id"]).title == "核对目录"
        with serve(directory) as url:
            assert json.loads(request(url, "/api/v1/tasks/" + record["id"])) == record
        archive = parent / "备份.zip"
        command("backup", archive, "--data-dir", directory, env=env)
        restored = Path(command("restore", archive, "--into", parent / "还原", env=env).stdout.strip())
        assert Workbench.open(restored).tasks.get(record["id"]).title == "核对目录"
    exercise_agent()


def exercise_agent():
    from importlib.metadata import version

    with TemporaryDirectory() as temp, socket.socket() as occupied:
        root = Path(temp)
        data = root / "工作台"
        index = root / "index"
        env = dict(os.environ, PERSONAL_WORKBENCH_DATA_DIR=str(data), PROCAT_STATE_DIR=str(index))

        def execute(*args):
            return subprocess.run([str(PROCAT), *args], env=env, cwd=root, capture_output=True,
                                  encoding="utf-8", timeout=25)

        def procat(*args):
            result = execute(*args)
            assert result.returncode == 0, result.stderr
            return json.loads(result.stdout)

        assert execute("--version").stdout.strip() == f"procat {version('personal-workbench')}"
        assert execute("--help").returncode == 0
        procat("workspace", "status", "--json")
        assert not data.exists() and not index.exists()
        initialized = procat("workspace", "init", "--json")
        assert initialized["created"] and initialized["status"] == "stopped"
        workspace_id = initialized["id"]
        assert any(item["id"] == workspace_id for item in procat("workspace", "list", "--json")["items"])
        repeated = procat("workspace", "init", "--json")
        assert repeated["id"] == workspace_id and not repeated["created"]
        # An unavailable alternate port is acceptable when another runner owns 8765.
        try:
            occupied.bind(("127.0.0.1", 8765))
            occupied.listen()
        except OSError:
            pass
        target = ("--workspace", workspace_id)
        start = ("workspace", "start", *target, "--json")
        try:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(2) as pool:
                starters = [pool.submit(procat, *start) for _ in range(2)]
                first, second = [future.result() for future in starters]
            assert first["id"] == second["id"] == workspace_id
            assert first["url"] == second["url"] and not first["url"].endswith(":8765")
            assert sorted((first["reused"], second["reused"])) == [False, True]
            ready = procat("workspace", "status", *target, "--json")
            assert ready["status"] == "ready"
            from personal_workbench.agent_http import HttpClient, ProCatError
            wrong = HttpClient(ready["url"])
            wrong.workspace_id = "00000000-0000-0000-0000-000000000000"
            try:
                wrong.request("POST", "/workspace/stop")
            except ProCatError as exc:
                assert exc.code == "workspace_mismatch"
            else:
                raise AssertionError("Shutdown accepted the wrong workspace ID.")
            note_payload = root / "笔记.json"
            text = "今天天气不错，调研 Transformer"
            note_payload.write_text(json.dumps({"title": "调研 Transformer", "body": text}, ensure_ascii=False),
                                    encoding="utf-8-sig")
            note = procat(*target, "create", "notes", "--json", f"@{note_payload}")
            assert procat(*target, "get", "notes", note["id"])["body"] == text
            second_note = procat(*target, "create", "notes", "--json", f"@{note_payload}")
            found = procat(*target, "resolve", "notes", "调研 Transformer")
            assert found["match"] == "ambiguous" and len(found["items"]) == 2
            current = procat(*target, "get", "notes", second_note["id"])
            assert procat(*target, "delete", "notes", current["id"], "--revision",
                          str(current["revision"]))["deleted"] == second_note["id"]
            assert procat(*target, "get", "notes", note["id"])["id"] == note["id"]
            tomorrow = (date.fromisoformat(ready["today"]) + timedelta(days=1)).isoformat()
            task = procat(*target, "create", "tasks", "--json", json.dumps({
                "title": "爬山", "status": "todo", "priority": "low", "due_date": tomorrow,
            }))
            readback = procat(*target, "get", "tasks", task["id"])
            assert readback["project_id"] is None and readback["due_date"] == tomorrow and readback["title"] == "爬山"
            assert "## 进行中" in procat(*target, "weekly")["body"]
            stop = ("workspace", "stop", *target, "--json")
            stopped = procat(*stop)
            assert stopped["status"] == "stopped" and not stopped["already_stopped"]
            assert procat(*stop)["already_stopped"]
            assert procat("workspace", "status", *target)["status"] == "stopped"
            assert procat(*start)["status"] == "ready"
            assert procat(*target, "get", "notes", note["id"])["body"] == text
            HttpClient(procat("workspace", "status", *target)["url"]).request("POST", "/workspace/stop")
            assert procat(*stop)["status"] == "stopped"
            with socket.socket() as free_port:
                free_port.bind(("127.0.0.1", 0))
                port = free_port.getsockname()[1]
            launched = command("serve", "--port", port, "--no-open", "--data-dir", data, env=env)
            assert launched.stdout.strip() == f"http://127.0.0.1:{port}"
            assert procat("workspace", "status", *target)["status"] == "ready"
            assert procat(*stop)["status"] == "stopped"
        finally:
            from personal_workbench.lifecycle import read_state
            runtime = read_state(index / f"{workspace_id}.json")
            if runtime.get("pid"):
                try:
                    os.kill(runtime["pid"], signal.SIGTERM)
                except ProcessLookupError:
                    pass
                from personal_workbench.lifecycle import probe
                from personal_workbench.agent_http import ProCatError
                for _ in range(80):
                    try:
                        probe(runtime["url"])
                    except ProCatError:
                        break
                    time.sleep(0.05)

        failed = Workbench.open(root / "corrupt")
        with failed._storage.connect() as db:
            db.execute("PRAGMA user_version = 999")
        env["PERSONAL_WORKBENCH_DATA_DIR"] = str(failed.data_dir)
        selection = ("--workspace", failed.id, "--json")
        error = execute("workspace", "start", *selection)
        assert error.returncode == 1 and json.loads(error.stderr)["error"]["code"] == "schema_incompatible"
        assert procat("workspace", "status", *selection)["status"] == "failed"


def export(destination):
    with TemporaryDirectory() as temp:
        with Workbench.open(temp) as wb:
            wb.settings.update(timezone="Asia/Shanghai", expected_revision=1)
            project = wb.projects.create(name="跨平台项目")
            tag = wb.tags.create(name="归类")
            entry = wb.notes.create(title="中文备份", project_id=project.id, tag_ids=[tag.id])
            entry = wb.notes.update(entry.id, body="# 历史", expected_revision=entry.revision)
            wb.attachments.upload("note", entry.id, BytesIO(BODY), filename="原始 附件.txt")
            wb.backup(destination)


def check_backup(source):
    import sqlite3

    with TemporaryDirectory() as temp:
        db_path = Path(temp) / "source.sqlite3"
        with ZipFile(source) as archive:
            db_path.write_bytes(archive.read("workbench.sqlite3"))
        from contextlib import closing
        with closing(sqlite3.connect(db_path)) as db:
            source_ids = db.execute("SELECT id, project_id FROM entries").fetchone()
        with Workbench.open(Workbench.restore(source, into=temp)) as wb:
            assert wb.settings.get().timezone == "Asia/Shanghai"
            item, = wb.notes.list().items
            assert (item.id, item.project_id) == source_ids
            assert (item.title, item.body, item.revision) == ("中文备份", "# 历史", 2)
            assert wb.projects.get(item.project_id).name == "跨平台项目"
            assert [wb.tags.get(tag).name for tag in item.tag_ids] == ["归类"]
            attachment, = wb.attachments.list("note", item.id).items
            assert attachment.filename == "原始 附件.txt"
            assert attachment.sha256 == hashlib.sha256(BODY).hexdigest()
            with wb.attachments.open(attachment.id) as stream:
                assert stream.read() == BODY


if __name__ == "__main__":
    action, *args = sys.argv[1:]
    {"smoke": exercise, "export": export, "restore": check_backup}[action](*args)
