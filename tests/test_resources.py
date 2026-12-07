import hashlib
import io
from datetime import UTC, date, datetime
from uuid import uuid4

import pytest

from personal_workbench import ConflictError, NotFoundError, ValidationError, Workbench, WorkbenchError
from personal_workbench import library, storage
from personal_workbench.errors import UploadTooLarge


@pytest.fixture
def wb(tmp_path):
    return Workbench.open(tmp_path)


def test_tasks_and_projects(wb, monkeypatch):
    monkeypatch.setattr(storage, "now", lambda: datetime(2026, 1, 1, 22, tzinfo=UTC))
    wb.settings.update(timezone="Asia/Shanghai", expected_revision=1)
    p = wb.projects.create(name=" Project ")
    t = wb.tasks.create(title="今日", status="todo", priority="low", project_id=p.id, due_date=date(2026, 1, 2))
    high = wb.tasks.create(title="Urgent", status="todo", priority="high", due_date=date(2026, 1, 2))
    late = wb.tasks.create(title="Late", status="todo", priority="low", due_date=date(2026, 1, 1))
    assert [item.id for item in wb.tasks.list(view="today").items] == [high.id, t.id]
    assert wb.tasks.list(view="overdue", status="todo").items == [late]
    assert wb.tasks.list(view="today", project_id=p.id).items == [t]
    done = wb.tasks.update(t.id, status="done", expected_revision=1)
    again = wb.tasks.update(t.id, status="done", expected_revision=done.revision)
    assert again.completed_at == done.completed_at
    archived = wb.projects.archive(p.id, expected_revision=1)
    assert wb.projects.archive(p.id, expected_revision=archived.revision) == archived
    assert wb.tasks.list(project_id=p.id).total == 0
    assert wb.tasks.list(project_id=p.id, include_archived=True).items == [again]
    with pytest.raises(ConflictError, match="Restore"):
        wb.tasks.update(t.id, status="todo", expected_revision=again.revision)
    p = wb.projects.restore(p.id, expected_revision=archived.revision)
    assert wb.projects.restore(p.id, expected_revision=p.revision) == p
    opened = wb.tasks.update(t.id, status="in_progress", expected_revision=again.revision)
    assert opened.completed_at is None
    archived = wb.projects.archive(p.id, expected_revision=p.revision)
    wb.projects.delete(p.id, expected_revision=archived.revision)
    detached = wb.tasks.get(t.id)
    assert (detached.project_id, detached.status, detached.due_date, detached.revision) == (
        None, opened.status, opened.due_date, opened.revision + 1,
    )


def test_library_search_and_archived_tags(wb):
    tag = wb.tags.create(name=" Café ")
    with pytest.raises(ConflictError):
        wb.tags.create(name="CAFE\u0301")
    with pytest.raises(ValidationError):
        wb.bookmarks.create(title="bad", url="javascript:alert(1)")
    p = wb.projects.create(name="Project %")
    note = wb.notes.create(title="One", body="literal _ and %", tag_ids=[tag.id], project_id=p.id)
    mark = wb.bookmarks.create(title="Two", url="https://example.org/report", tag_ids=[tag.id])
    assert [r.id for r in wb.search("CAFE\u0301 REPORT").items] == [mark.id]
    assert [r.id for r in wb.search("% _").items] == [note.id]
    assert wb.notes.list(tag_id=tag.id, project_id=p.id).items == [note]
    archived = wb.projects.archive(p.id, expected_revision=1)
    done = wb.tasks.create(title="One", status="done", priority="low")
    assert wb.search("ONE").total == 0
    assert {r.id for r in wb.search("ONE", include_archived=True).items} == {note.id, done.id}
    tag = wb.tags.update(tag.id, name="Renamed", expected_revision=1)
    assert wb.search("renamed report").total == 1
    with pytest.raises(ConflictError) as caught:
        wb.tags.delete(tag.id, expected_revision=tag.revision)
    assert caught.value.code == "tag_in_use_by_archived_entry"
    wb.projects.delete(p.id, expected_revision=archived.revision)
    note = wb.notes.get(note.id)
    assert note.project_id is None and note.tag_ids == [tag.id]
    wb.tags.delete(tag.id, expected_revision=tag.revision)
    assert wb.notes.get(note.id).tag_ids == []


def test_pagination_and_large_search(wb):
    ids = sorted(str(uuid4()) for _ in range(10_000))
    with wb._storage.write() as db:
        db.executemany(
            """INSERT INTO tasks (id,title,search_title,description,search_description,status,
               priority,revision,created_at,updated_at) VALUES (?, 'x', 'x', '', '', 'todo', 'none',
               1, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')""",
            ((record_id,) for record_id in reversed(ids)),
        )
    page = wb.search("x", offset=9950)
    assert [row.id for row in page.items] == ids[9950:]
    assert (page.total, page.next_offset) == (10_000, None)
    assert wb.tasks.list(limit=3).next_offset == 3


def test_attachments(wb, monkeypatch):
    note = wb.notes.create(title="Files")
    source = b"sample bytes"
    sample = wb.attachments.upload("note", note.id, io.BytesIO(source), filename="附件.txt")
    assert sample.sha256 == hashlib.sha256(source).hexdigest()
    other = Workbench.open(wb.data_dir)
    assert other.attachments.list("note", note.id).items == [sample]
    with other.attachments.open(sample.id) as stream:
        wb.attachments.delete(sample.id)
        assert stream.read() == source
    with pytest.raises(NotFoundError):
        wb.attachments.get(sample.id)
    missing = wb.attachments.upload("note", note.id, io.BytesIO(source), filename="copy.txt")
    (wb._storage.objects / missing.id).unlink()
    with pytest.raises(WorkbenchError) as caught:
        wb.attachments.open(missing.id)
    assert caught.value.code == "attachment_missing"
    monkeypatch.setattr(library, "ATTACHMENT_LIMIT", 2)
    with pytest.raises(UploadTooLarge):
        wb.attachments.upload("note", note.id, io.BytesIO(source), filename="copy.txt")
    assert not list(wb._storage.temp.iterdir())
    wb.notes.delete(note.id, expected_revision=note.revision)
    with pytest.raises(NotFoundError):
        wb.attachments.get(missing.id)


def test_failed_upload_rolls_back_and_reclaims_object(wb):
    note = wb.notes.create(title="Files")
    with wb._storage.write() as db:
        db.execute("""CREATE TRIGGER fail_attachment BEFORE INSERT ON attachments
                      BEGIN SELECT RAISE(ABORT, 'attachment test rollback'); END""")
    with pytest.raises(Exception, match="attachment test rollback"):
        wb.attachments.upload("note", note.id, io.BytesIO(b"x"), filename="test.txt")
    assert not list(wb._storage.objects.iterdir())
    assert wb.attachments.list("note", note.id).total == 0
