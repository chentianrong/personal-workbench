import json
import socket
import subprocess
import sys
import time
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from personal_workbench import Workbench
from personal_workbench import lifecycle, procat
from personal_workbench.agent_http import HttpClient, ProCatError


@pytest.fixture
def command(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PROCAT_STATE_DIR", str(tmp_path / "index"))
    monkeypatch.setenv("PERSONAL_WORKBENCH_DATA_DIR", str(tmp_path / "preview-workbench"))
    return procat


def run(command, target, *args, query=None, values=None, where=None):
    argv = [*target, *args]
    for flag, data in (("--query", query), ("--json", values), ("--where", where)):
        if data is not None:
            argv.extend((flag, json.dumps(data, ensure_ascii=False)))
    return command.run(command.parser().parse_args(argv))


@pytest.fixture
def workspace(tmp_path, command):
    path = tmp_path / "preview-workbench"
    wb = Workbench.open(path)
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        port = server.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    process = subprocess.Popen(
        [sys.executable, "-c", "import sys; from personal_workbench.cli import main; sys.exit(main())",
         "serve", "--foreground", "--port", str(port), "--data-dir", str(path), "--no-open"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(80):
            try:
                lifecycle.probe(url)
                break
            except ProCatError as exc:
                if exc.code != "service_unavailable" or process.poll() is not None:
                    raise
                time.sleep(0.05)
        else:
            pytest.fail("Temporary ProCat server did not become ready.")
        lifecycle.remember(wb.id, path, url=url)
        yield wb, ["--workspace", wb.id]
    finally:
        process.terminate()
        process.communicate(timeout=10)


def test_target_and_resources(command, workspace, tmp_path, monkeypatch):
    wb, target = workspace
    status = run(command, [], "workspace", "status", *target, "--json")
    assert Path(status["data_dir"]) == wb.data_dir
    with pytest.raises(command.ProCatError, match="Workspace ID|--workspace"):
        run(command, [], "create", "tasks", values={"title": "预览"})
    other_workspace = Workbench.open(tmp_path / "other")
    lifecycle.remember(other_workspace.id, other_workspace.data_dir, url=status["url"])
    with pytest.raises(command.ProCatError) as denied:
        run(command, ["--workspace", other_workspace.id], "create", "tasks", values={"title": "误写"})
    assert denied.value.code == "workspace_mismatch"
    client = HttpClient(status["url"])
    client.workspace_id = other_workspace.id
    with pytest.raises(ProCatError) as at_server:
        client.request("POST", "/tasks", body={"title": "误写"})
    assert at_server.value.code == "workspace_mismatch" and wb.tasks.list().total == 0

    project = run(command, target, "create", "projects", values={"name": "官网改版"})
    other = run(command, target, "create", "projects", values={"name": "另一个项目"})
    first = run(command, target, "create", "tasks", values={
        "title": "核对目录", "project_id": project["id"], "status": "未开始", "priority": "高",
    })
    run(command, target, "create", "tasks", values={
        "title": "核对目录", "project_id": other["id"], "status": "todo", "priority": "low",
    })
    scoped = run(command, target, "resolve", "tasks", "核对目录", query={"project_id": project["id"]})
    assert scoped["match"] == "unique"
    assert first["status"] == "todo" and first["priority"] == "high"
    completed = run(command, target, "update", "tasks", scoped["items"][0]["id"], "--revision", "1",
                    values={"status": "已完成"})
    assert completed["status"] == "done"
    ambiguous = run(command, target, "resolve", "tasks", "核对目录", query={"limit": 1})
    assert ambiguous["match"] == "ambiguous" and len(ambiguous["items"]) == 2
    assert sum(task["status"] == "done" for task in ambiguous["items"]) == 1
    with pytest.raises(command.ProCatError) as conflict:
        run(command, target, "update", "tasks", first["id"], "--revision", "1", values={"status": "进行中"})
    assert conflict.value.code == "revision_conflict"
    reopened = run(command, target, "update", "tasks", first["id"], "--revision", "2", values={"status": "进行中"})
    assert reopened["completed_at"] is None
    assert run(command, target, "search", "核对")[0]["title"] == "核对目录"
    assert run(command, target, "archive", other["id"], "--revision", "1")["archived_at"]
    assert run(command, target, "restore-project", other["id"], "--revision", "2")["archived_at"] is None
    tag = run(command, target, "create", "tags", values={"name": "参考"})
    note = run(command, target, "create", "notes", values={"title": "笔记", "tag_ids": [tag["id"]]})
    bookmark = run(command, target, "create", "bookmarks", values={"title": "书签", "url": "https://example.org"})
    assert run(command, target, "get", "notes", note["id"])["tag_ids"] == [tag["id"]]
    assert run(command, target, "delete", "bookmarks", bookmark["id"], "--revision", "1")["deleted"] == bookmark["id"]
    assert run(command, target, "timezone", "Asia/Shanghai", "--revision", "1")["timezone"] == "Asia/Shanghai"


def test_files_and_restored_workspace(command, workspace, tmp_path):
    original, target = workspace
    note = original.notes.create(title="原始笔记")
    source = tmp_path / "资料.txt"
    source.write_text("附件内容", encoding="utf-8")
    attached = run(command, target, "upload", "notes", note.id, str(source))
    assert attached["filename"] == source.name
    assert run(command, target, "attachments", "notes", note.id)[0]["id"] == attached["id"]
    downloaded = tmp_path / "download.txt"
    run(command, target, "download", attached["id"], str(downloaded))
    assert downloaded.read_bytes() == source.read_bytes()
    with pytest.raises(command.ProCatError) as collision:
        run(command, target, "download", attached["id"], str(downloaded))
    assert collision.value.code == "destination_exists"
    archive = tmp_path / "backup.zip"
    assert run(command, target, "backup", str(archive))["path"] == str(archive)
    result = run(command, target, "restore-workspace", str(archive))
    assert Path(result["data_dir"]) != original.data_dir
    recovered = Workbench.open(result["data_dir"])
    assert result["id"] == recovered.id != original.id
    assert recovered.data_dir.parent == original.data_dir.parent / "personal-workbench-restores"
    assert recovered.notes.get(note.id).title == note.title
    assert run(command, [], "workspace", "status", *target)["data_dir"] == str(original.data_dir)
    run(command, target, "delete-attachment", attached["id"])
    assert not run(command, target, "attachments", "notes", note.id)
    assert recovered.attachments.list("note", note.id).total == 1


def test_batch_reads_all_before_writing(command, workspace):
    wb, target = workspace
    project = wb.projects.create(name="批次")
    tasks = [wb.tasks.create(title=f"任务{i}", project_id=project.id, status="todo", priority="high") for i in range(5)]
    completed = wb.tasks.create(title="已完成", project_id=project.id, status="done", priority="high")
    results = run(command, target, "batch-update", query={"project_id": project.id, "priority": "high", "limit": 2},
                  where={"status": ["未开始", "进行中"]}, values={"due_date": "2026-12-04"})
    assert {entry["id"] for entry in results["updated"]} == {task.id for task in tasks}
    assert not results["skipped"] and not results["failed"]
    assert wb.tasks.get(completed.id).due_date is None
    assert len(run(command, target, "list", "tasks", query={"due_from": "2026-12-04", "due_to": "2026-12-04"})) == 5


def test_version_conflict_and_lost_response(command, workspace):
    wb, target = workspace
    client, settings = lifecycle.ready_client(wb.id)
    original_request = client.request
    task = wb.tasks.create(title="初始", status="todo", priority="high")
    path = command.record_path("tasks", task.id)

    def interfere(method, resource, **kwargs):
        if method == "PATCH" and resource == path:
            current = wb.tasks.get(task.id)
            wb.tasks.update(task.id, priority="low", expected_revision=current.revision)
        return original_request(method, resource, **kwargs)

    client.request = interfere
    result = command.batch_update(client, settings, {}, {}, {"priority": "medium"})
    assert result["failed"][0]["error"]["code"] == "revision_conflict"
    assert wb.tasks.get(task.id).priority == "low"

    posts = 0

    def lost_response(method, resource, **kwargs):
        nonlocal posts
        result = original_request(method, resource, **kwargs)
        if method == "POST":
            posts += 1
            raise command.ProCatError("result_unknown", "Simulated lost response")
        return result

    client.request = lost_response
    with pytest.raises(command.ProCatError) as error:
        command.create(client, "tasks", {"title": "已保存", "status": "todo", "priority": "low"})
    assert error.value.code == "result_unknown"
    assert error.value.details["recheck"]["match"] == "unique"
    assert posts == 1


def test_weekly_local_boundary_and_save(command, workspace, monkeypatch):
    wb, target = workspace
    wb.settings.update(timezone="Asia/Shanghai", expected_revision=1)
    project = wb.projects.create(name="归档样例")
    from personal_workbench import storage
    monkeypatch.setattr(storage, "now", lambda: datetime(2026, 11, 29, 16, tzinfo=UTC))
    wb.tasks.create(title="当地周一完成", project_id=project.id, status="done", priority="low")
    wb.projects.archive(project.id, expected_revision=1)
    monkeypatch.setattr(storage, "now", lambda: datetime(2026, 11, 29, 15, 59, tzinfo=UTC))
    wb.tasks.create(title="当地上周完成", status="done", priority="low")
    wb.tasks.create(title="当前进行中", status="in_progress", priority="low", due_date=date(2000, 1, 1))
    result = run(command, target, "weekly", "--week", "2026-12-02")
    assert result["start"] == "2026-11-30" and result["end"] == "2026-12-06"
    assert result["body"].splitlines()[0] == "# " + result["title"]
    assert "工作台时区：Asia/Shanghai" in result["body"]
    assert "当地周一完成（完成 2026-11-30）" in result["body"]
    assert "当前进行中（截止 2000-01-01）" in result["body"]
    assert "当地周一完成" in result["body"] and "当地上周完成" not in result["body"]
    assert result["body"].count("当前进行中") == 2
    assert wb.notes.list().total == 0
    saved = run(command, target, "weekly", "--week", "2026-12-02", "--save")
    assert wb.notes.get(saved["note"]["id"]).body == saved["body"]

def test_cli_from_another_directory(workspace, tmp_path):
    wb, target = workspace
    request = tmp_path / "新任务.json"
    request.write_text(json.dumps({
        "title": "核对目录", "status": "todo", "priority": "low",
    }, ensure_ascii=False), encoding="utf-8-sig")
    result = subprocess.run([sys.executable, "-m", "personal_workbench.procat", *target,
                             "create", "tasks", "--json", "@" + str(request)],
                            cwd=tmp_path, capture_output=True, encoding="utf-8")
    assert result.returncode == 0, result.stderr
    task = json.loads(result.stdout)
    assert wb.tasks.get(task["id"]).title == "核对目录"
