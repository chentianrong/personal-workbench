"""Verify an installed wheel and exchange a real backup fixture between hosts."""
import hashlib
import json
import os
import socket
import subprocess
import sys
import sysconfig
import time
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import Request, urlopen
from zipfile import ZipFile

from personal_workbench import Workbench

BODY = "原始附件\n".encode("utf-8")
WRITE = {"X-Workbench-Request": "1", "Content-Type": "application/json"}
CLI = Path(sysconfig.get_path("scripts")) / ("personal-workbench.exe" if os.name == "nt" else "personal-workbench")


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
    args = ["serve", "--no-open", "--data-dir", str(path), "--port", str(port)]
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
        env = dict(os.environ, PERSONAL_WORKBENCH_DATA_DIR=str(parent / "默认 目录"), PYTHONIOENCODING="utf-8")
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
            record = json.loads(request(url, "/api/v1/tasks", payload={"title": "核对目录"}))
            assert Workbench.open(directory).tasks.get(record["id"]).title == "核对目录"
        with serve(directory) as url:
            assert json.loads(request(url, "/api/v1/tasks/" + record["id"])) == record
        archive = parent / "备份.zip"
        command("backup", archive, "--data-dir", directory, env=env)
        restored = Path(command("restore", archive, "--into", parent / "还原", env=env).stdout.strip())
        assert Workbench.open(restored).tasks.get(record["id"]).title == "核对目录"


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
