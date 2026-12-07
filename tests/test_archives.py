import errno
import io
import json
from concurrent.futures import ThreadPoolExecutor
from zipfile import ZipFile

import pytest

from personal_workbench import Workbench, WorkbenchError
from personal_workbench import archives


def test_backup_consistency_and_repeat_restore(tmp_path):
    wb = Workbench.open(tmp_path / "source")
    wb.settings.update(timezone="Asia/Shanghai", expected_revision=1)
    project = wb.projects.create(name="活跃项目")
    tag = wb.tags.create(name="标签")
    note = wb.notes.create(title="记录", project_id=project.id, tag_ids=[tag.id])
    attachment = wb.attachments.upload("note", note.id, io.BytesIO(b"attachment"), filename="文件.txt")
    destination = tmp_path / "backup.zip"
    with ThreadPoolExecutor() as pool:
        change = pool.submit(wb.tasks.create, title="Concurrent", status="todo", priority="low")
        assert wb.backup(destination) == destination
        change.result()
    with pytest.raises(WorkbenchError, match="already exists"):
        wb.backup(destination)
    first, second = [Workbench.open(Workbench.restore(destination, into=tmp_path / "copies")) for _ in range(2)]
    assert first.data_dir != second.data_dir != wb.data_dir
    assert first.settings.get().timezone == "Asia/Shanghai"
    assert first.notes.get(note.id) == note
    assert first.attachments.get(attachment.id) == attachment
    with first.attachments.open(attachment.id) as file:
        assert file.read() == b"attachment"
    (wb._storage.objects / attachment.id).unlink()
    with pytest.raises(WorkbenchError) as missing:
        wb.backup(tmp_path / "missing.zip")
    assert missing.value.code == "attachment_missing" and missing.value.details["id"] == attachment.id


def test_invalid_backup_size_version_and_interruption(tmp_path, monkeypatch):
    wb = Workbench.open(tmp_path / "source")
    backup = wb.backup(tmp_path / "original.zip")
    with ZipFile(backup) as original:
        contents = {name: original.read(name) for name in original.namelist()}
    destination = tmp_path / "restores"
    with pytest.raises(WorkbenchError) as invalid:
        Workbench.restore(io.BytesIO(b"invalid zip"), into=destination)
    assert invalid.value.code == "invalid_backup"
    manifest = json.loads(contents["manifest.json"])
    for key, value, code in (("format_version", 999, "schema_incompatible"), ("schema_version", 999, "schema_incompatible")):
        stream = io.BytesIO()
        with ZipFile(stream, "w") as malformed:
            for name, data in contents.items():
                malformed.writestr(name, json.dumps({**manifest, key: value}) if name == "manifest.json" else data)
        stream.seek(0)
        with pytest.raises(WorkbenchError) as version:
            Workbench.restore(stream, into=destination)
        assert version.value.code == code
    with monkeypatch.context() as patch:
        patch.setattr(archives, "COMPRESSED_LIMIT", 1)
        with pytest.raises(WorkbenchError) as limit:
            Workbench.restore(backup, into=destination)
        assert limit.value.code == "upload_too_large"

    def interrupted(*args):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(archives, "validate_database", interrupted)
        with pytest.raises(KeyboardInterrupt):
            Workbench.restore(backup, into=destination)
    assert not list(destination.iterdir())
    assert Workbench.open(wb.data_dir).settings.get().revision == 1


def test_backup_no_disk_space(tmp_path, monkeypatch):
    wb = Workbench.open(tmp_path / "source")

    def out_of_space(*args, **kwargs):
        raise OSError(errno.ENOSPC, "test full")

    monkeypatch.setattr(archives, "TemporaryDirectory", out_of_space)
    with pytest.raises(WorkbenchError) as caught:
        wb.backup(tmp_path / "backup.zip")
    assert caught.value.code == "insufficient_space"
    assert not (tmp_path / "backup.zip").exists()
