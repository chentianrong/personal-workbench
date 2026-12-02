from datetime import date
from unicodedata import normalize
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from .errors import ConflictError, NotFoundError, RevisionConflict, ValidationError
from .models import DTO, Entry, EntryKind, Page, Priority, Project, Status, Tag, Task, View
from . import storage

UNSET = object()
ACTIVE = "(r.project_id IS NULL OR EXISTS (SELECT 1 FROM projects p WHERE p.id = r.project_id AND p.archived_at IS NULL))"


def folded(value):
    return normalize("NFC", value).casefold()


def string(value, field, *, limit=None, trim=False, max_bytes=None):
    if not isinstance(value, str):
        raise ValidationError("invalid_field", "Expected text.", field=field)
    if trim:
        value = value.strip()
    try:
        size = len(value.encode("utf-8"))
    except UnicodeEncodeError as exc:
        raise ValidationError("invalid_field", "Expected valid Unicode text.", field=field) from exc
    if (trim and not value) or (limit is not None and len(value) > limit) or (
        max_bytes is not None and size > max_bytes
    ) or "\0" in value:
        raise ValidationError("invalid_field", "Invalid text or length.", field=field)
    return value


def identifier(value, field="id"):
    try:
        if not isinstance(value, str):
            raise ValueError
        return str(UUID(value))
    except ValueError as exc:
        raise ValidationError("invalid_field", "Expected a UUID.", field=field) from exc


def check_revision(current, expected):
    if type(expected) is not int or expected < 1:
        raise ValidationError("invalid_revision", "Expected revision must be a positive integer.")
    if current != expected:
        raise RevisionConflict(current)


def choice(value, options, field):
    if value not in options:
        raise ValidationError("invalid_field", "Unknown option.", field=field)
    return value


def calendar_date(value, field):
    if value is None:
        return None
    if type(value) is not date:
        raise ValidationError("invalid_field", "Expected a calendar date.", field=field)
    return value.isoformat()


def link(value):
    value = string(value, "url", limit=4096)
    try:
        url = urlsplit(value)
        if (url.scheme not in ("http", "https") or not url.hostname
                or any(char.isspace() or ord(char) < 32 for char in value)):
            raise ValueError
        _ = url.port
    except ValueError as exc:
        raise ValidationError("invalid_field", "Enter a valid HTTP or HTTPS URL.", field="url") from exc
    return value


def ensure_project(db, project_id):
    if project_id is None:
        return None
    project_id = identifier(project_id, "project_id")
    row = db.execute("SELECT archived_at FROM projects WHERE id = ?", (project_id,)).fetchone()
    if row is None:
        raise NotFoundError()
    if row["archived_at"] is not None:
        raise ConflictError("project_archived", "Restore the project before editing its contents.")
    return project_id


def paginate(db, source, where, params, order, offset, limit, convert, columns="r.*"):
    if type(offset) is not int or not 0 <= offset <= (2**63 - 1):
        raise ValidationError("invalid_pagination", "Offset must be a nonnegative integer.")
    if type(limit) is not int or not 1 <= limit <= 200:
        raise ValidationError("invalid_pagination", "Limit must be between 1 and 200.")
    clause = " WHERE " + " AND ".join(where) if where else ""
    total = db.execute(f"SELECT count(*) FROM {source}{clause}", params).fetchone()[0]
    rows = db.execute(f"SELECT {columns} FROM {source}{clause} ORDER BY {order} LIMIT ? OFFSET ?",
                      (*params, limit, offset)).fetchall()
    items = [convert(row) for row in rows]
    end = offset + len(items)
    return Page(items=items, total=total, next_offset=end if end < total else None)


def ordering(field, direction, allowed):
    choice(field, allowed, "sort")
    choice(direction, ("asc", "desc"), "direction")
    return f"r.{field} {direction.upper()}, r.id ASC"


def where_project(where, params, project_id, *, include_archived, unassigned=False):
    if not include_archived:
        where.append(ACTIVE)
    if project_id is not None:
        where.append("r.project_id = ?")
        params.append(identifier(project_id, "project_id"))
    if unassigned:
        where.append("r.project_id IS NULL")


class Records:
    table: str
    model: type[DTO]

    def __init__(self, store):
        self.store = store

    def _row(self, db, record_id):
        row = db.execute(f"SELECT * FROM {self.table} WHERE id = ?", (identifier(record_id),)).fetchone()
        if row is None:
            raise NotFoundError()
        return row

    def _convert(self, db, row):
        return self.model.model_validate(dict(row))

    def _insert(self, db, fields):
        stamp = storage.timestamp()
        record_id = str(uuid4())
        fields = dict(fields, id=record_id, revision=1, created_at=stamp, updated_at=stamp)
        placeholders = ", ".join("?" for _ in fields)
        db.execute(f"INSERT INTO {self.table} ({', '.join(fields)}) VALUES ({placeholders})",
                   tuple(fields.values()))
        return self._row(db, record_id)

    def _edit(self, db, record_id, fields):
        if fields:
            changes = ", ".join(f"{name} = ?" for name in fields)
            db.execute(f"UPDATE {self.table} SET {changes}, revision = revision + 1, updated_at = ? WHERE id = ?",
                       (*fields.values(), storage.timestamp(), record_id))
        return self._row(db, record_id)

    def _editable(self, db, record_id, expected_revision):
        row = self._row(db, record_id)
        check_revision(row["revision"], expected_revision)
        if "project_id" in row.keys():
            ensure_project(db, row["project_id"])
        return row

    def get(self, record_id: str):
        with self.store.read() as db:
            return self._convert(db, self._row(db, record_id))

    def delete(self, record_id: str, *, expected_revision: int) -> None:
        with self.store.write() as db:
            row = self._editable(db, record_id, expected_revision)
            db.execute(f"DELETE FROM {self.table} WHERE id = ?", (row["id"],))


def project_fields(name=UNSET, description=UNSET):
    fields = {}
    if name is not UNSET:
        fields["name"] = string(name, "name", trim=True, limit=200)
        fields["search_name"] = folded(fields["name"])
    if description is not UNSET:
        fields["description"] = string(description, "description")
        fields["search_description"] = folded(fields["description"])
    return fields


class Projects(Records):
    table = "projects"
    model = Project

    def _convert(self, db, row):
        record_id = row["id"]
        counts = db.execute(
            """SELECT (SELECT count(*) FROM tasks WHERE project_id = ?),
                      (SELECT count(*) FROM entries WHERE project_id = ?)""",
            (record_id, record_id),
        ).fetchone()
        return Project(**dict(row), task_count=counts[0], entry_count=counts[1])

    def create(self, *, name: str, description: str = "") -> Project:
        with self.store.write() as db:
            return self._convert(db, self._insert(db, project_fields(name, description)))

    def list(self, *, include_archived=False, archived=None, offset=0, limit=50,
             sort="updated_at", direction="desc") -> Page[Project]:
        where = []
        if archived is not None:
            where.append("r.archived_at IS NOT NULL" if archived else "r.archived_at IS NULL")
        elif not include_archived:
            where.append("r.archived_at IS NULL")
        order = ordering(sort, direction, ("updated_at", "created_at", "name"))
        with self.store.read() as db:
            return paginate(db, "projects r", where, [], order, offset, limit,
                            lambda row: self._convert(db, row))

    def update(self, record_id: str, *, expected_revision: int, name=UNSET, description=UNSET) -> Project:
        fields = project_fields(name, description)
        with self.store.write() as db:
            row = self._editable(db, record_id, expected_revision)
            return self._convert(db, self._edit(db, row["id"], fields))

    def _archive(self, record_id, expected_revision, archived):
        with self.store.write() as db:
            row = self._editable(db, record_id, expected_revision)
            if (row["archived_at"] is not None) != archived:
                row = self._edit(db, row["id"], {"archived_at": storage.timestamp() if archived else None})
            return self._convert(db, row)

    def archive(self, record_id: str, *, expected_revision: int) -> Project:
        return self._archive(record_id, expected_revision, True)

    def restore(self, record_id: str, *, expected_revision: int) -> Project:
        return self._archive(record_id, expected_revision, False)

    def delete(self, record_id: str, *, expected_revision: int) -> None:
        with self.store.write() as db:
            row = self._editable(db, record_id, expected_revision)
            stamp = storage.timestamp()
            for table in ("tasks", "entries"):
                db.execute(f"""UPDATE {table} SET project_id = NULL, revision = revision + 1,
                                updated_at = ? WHERE project_id = ?""", (stamp, row["id"]))
            db.execute("DELETE FROM projects WHERE id = ?", (row["id"],))


def task_fields(db, *, title=UNSET, description=UNSET, status=UNSET, priority=UNSET,
                project_id=UNSET, due_date=UNSET, previous=None):
    fields = {}
    if title is not UNSET:
        fields["title"] = string(title, "title", trim=True, limit=200)
        fields["search_title"] = folded(fields["title"])
    if description is not UNSET:
        fields["description"] = string(description, "description")
        fields["search_description"] = folded(fields["description"])
    if status is not UNSET:
        fields["status"] = choice(status, ("todo", "in_progress", "done"), "status")
        if status == "done":
            completed = previous["completed_at"] if previous is not None else None
            fields["completed_at"] = completed or storage.timestamp()
        else:
            fields["completed_at"] = None
    if priority is not UNSET:
        fields["priority"] = choice(priority, ("none", "low", "medium", "high"), "priority")
    if due_date is not UNSET:
        fields["due_date"] = calendar_date(due_date, "due_date")
    if project_id is not UNSET:
        fields["project_id"] = ensure_project(db, project_id)
    return fields


class Tasks(Records):
    table = "tasks"
    model = Task

    def create(self, *, title: str, description: str = "", status: Status = "todo",
               priority: Priority = "none", due_date: date | None = None,
               project_id: str | None = None) -> Task:
        with self.store.write() as db:
            fields = task_fields(db, title=title, description=description, status=status,
                                 priority=priority, due_date=due_date, project_id=project_id)
            return self._convert(db, self._insert(db, fields))

    def update(self, record_id: str, *, expected_revision: int, title=UNSET, description=UNSET,
               status=UNSET, priority=UNSET, due_date=UNSET, project_id=UNSET) -> Task:
        with self.store.write() as db:
            row = self._editable(db, record_id, expected_revision)
            fields = task_fields(db, title=title, description=description, status=status,
                                 priority=priority, due_date=due_date, project_id=project_id, previous=row)
            return self._convert(db, self._edit(db, row["id"], fields))

    def list(self, *, view: View = "all", project_id: str | None = None, status: Status | None = None,
             priority: Priority | None = None, due_from: date | None = None, due_to: date | None = None,
             include_archived=False, offset=0, limit=50, sort="updated_at", direction="desc") -> Page[Task]:
        choice(view, ("all", "inbox", "today", "overdue"), "view")
        dated_view = view in ("today", "overdue")
        where, params = [], []
        where_project(where, params, project_id, include_archived=include_archived and not dated_view,
                      unassigned=view == "inbox")
        if status is not None:
            where.append("r.status = ?")
            params.append(choice(status, ("todo", "in_progress", "done"), "status"))
        if priority is not None:
            where.append("r.priority = ?")
            params.append(choice(priority, ("none", "low", "medium", "high"), "priority"))
        for value, field, operator in ((due_from, "due_from", ">="), (due_to, "due_to", "<=")):
            if value is not None:
                where.append(f"r.due_date {operator} ?")
                params.append(calendar_date(value, field))
        order = ordering(sort, direction, ("updated_at", "created_at", "due_date", "title", "status"))
        with self.store.read() as db:
            if dated_view:
                zone = db.execute("SELECT timezone FROM settings WHERE id = 1").fetchone()[0]
                today = storage.now().astimezone(storage.timezone_for(zone)).date()
                where.extend(("r.status != 'done'", "r.due_date = ?" if view == "today" else "r.due_date < ?"))
                params.append(today.isoformat())
                order = ("r.due_date ASC, CASE r.priority WHEN 'high' THEN 3 WHEN 'medium' THEN 2 "
                         "WHEN 'low' THEN 1 ELSE 0 END DESC, r.id ASC")
            return paginate(db, "tasks r", where, params, order, offset, limit,
                            lambda row: self._convert(db, row))


class Entries(Records):
    table = "entries"
    model = Entry

    def __init__(self, store, kind: EntryKind):
        super().__init__(store)
        self.kind = kind

    def _row(self, db, record_id):
        row = super()._row(db, record_id)
        if row["kind"] != self.kind:
            raise NotFoundError()
        return row

    def _convert(self, db, row):
        tags = db.execute("SELECT tag_id FROM entry_tags WHERE entry_id = ? ORDER BY tag_id", (row["id"],))
        return Entry(**dict(row), tag_ids=[tag[0] for tag in tags])

    def _fields(self, db, title, body, url, project_id):
        fields = {}
        if title is not UNSET:
            fields["title"] = string(title, "title", trim=True, limit=200)
            fields["search_title"] = folded(fields["title"])
        if body is not UNSET:
            fields["body"] = string(body, "body", max_bytes=1024 * 1024)
            fields["search_body"] = folded(fields["body"])
        if url is not UNSET:
            if self.kind == "note" and url is not None:
                raise ValidationError("invalid_field", "Notes do not have a URL.", field="url")
            fields["url"] = link(url) if self.kind == "bookmark" else None
            fields["search_url"] = folded(fields["url"] or "")
        if project_id is not UNSET:
            fields["project_id"] = ensure_project(db, project_id)
        return fields

    def _replace_tags(self, db, record_id, tag_ids):
        if not isinstance(tag_ids, (list, tuple)):
            raise ValidationError("invalid_field", "Expected a list of tag IDs.", field="tag_ids")
        ids = sorted({identifier(tag_id, "tag_ids") for tag_id in tag_ids})
        for tag_id in ids:
            if db.execute("SELECT 1 FROM tags WHERE id = ?", (tag_id,)).fetchone() is None:
                raise NotFoundError()
        db.execute("DELETE FROM entry_tags WHERE entry_id = ?", (record_id,))
        db.executemany("INSERT INTO entry_tags VALUES (?, ?)", ((record_id, tag_id) for tag_id in ids))

    def create(self, *, title: str, body: str = "", url: str | None = None, project_id: str | None = None,
               tag_ids: list[str] | tuple[str, ...] = ()) -> Entry:
        with self.store.write() as db:
            fields = self._fields(db, title, body, url, project_id)
            row = self._insert(db, dict(fields, kind=self.kind))
            self._replace_tags(db, row["id"], tag_ids)
            return self._convert(db, row)

    def update(self, record_id: str, *, expected_revision: int, title=UNSET, body=UNSET, url=UNSET,
               project_id=UNSET, tag_ids=UNSET) -> Entry:
        with self.store.write() as db:
            row = self._editable(db, record_id, expected_revision)
            fields = self._fields(db, title, body, url, project_id)
            if tag_ids is not UNSET:
                self._replace_tags(db, row["id"], tag_ids)
                fields["title"] = fields.get("title", row["title"])
            return self._convert(db, self._edit(db, row["id"], fields))

    def list(self, *, project_id=None, unassigned=False, tag_id=None, include_archived=False,
             offset=0, limit=50, sort="updated_at", direction="desc") -> Page[Entry]:
        where, params = ["r.kind = ?"], [self.kind]
        where_project(where, params, project_id, include_archived=include_archived, unassigned=unassigned)
        if tag_id is not None:
            where.append("EXISTS (SELECT 1 FROM entry_tags et WHERE et.entry_id = r.id AND et.tag_id = ?)")
            params.append(identifier(tag_id, "tag_id"))
        order = ordering(sort, direction, ("updated_at", "created_at", "title"))
        with self.store.read() as db:
            return paginate(db, "entries r", where, params, order, offset, limit,
                            lambda row: self._convert(db, row))

    def delete(self, record_id: str, *, expected_revision: int) -> None:
        with self.store.lock():
            with self.store.transaction() as db:
                row = self._editable(db, record_id, expected_revision)
                ids = [item[0] for item in db.execute("SELECT id FROM attachments WHERE entry_id = ?", (row["id"],))]
                db.execute("DELETE FROM entries WHERE id = ?", (row["id"],))
            for attachment_id in ids:
                self.store.remove_object(attachment_id)


class Tags(Records):
    table = "tags"
    model = Tag

    def _fields(self, db, name, exclude=None):
        name = string(name, "name", trim=True, limit=64)
        normalized = folded(name)
        match = db.execute("SELECT id FROM tags WHERE normalized_name = ?", (normalized,)).fetchone()
        if match is not None and match["id"] != exclude:
            raise ConflictError("tag_name_conflict", "A tag with that name already exists.")
        return {"name": name, "normalized_name": normalized}

    def create(self, *, name: str) -> Tag:
        with self.store.write() as db:
            return self._convert(db, self._insert(db, self._fields(db, name)))

    def update(self, record_id: str, *, expected_revision: int, name=UNSET) -> Tag:
        with self.store.write() as db:
            row = self._editable(db, record_id, expected_revision)
            fields = self._fields(db, name, row["id"]) if name is not UNSET else {}
            return self._convert(db, self._edit(db, row["id"], fields))

    def list(self, *, offset=0, limit=50, sort="updated_at", direction="desc") -> Page[Tag]:
        order = ordering(sort, direction, ("updated_at", "created_at", "name"))
        with self.store.read() as db:
            return paginate(db, "tags r", [], [], order, offset, limit, lambda row: self._convert(db, row))

    def delete(self, record_id: str, *, expected_revision: int) -> None:
        with self.store.write() as db:
            row = self._editable(db, record_id, expected_revision)
            if db.execute("""SELECT 1 FROM entry_tags et JOIN entries e ON e.id = et.entry_id
                             JOIN projects p ON p.id = e.project_id
                             WHERE et.tag_id = ? AND p.archived_at IS NOT NULL LIMIT 1""",
                          (row["id"],)).fetchone():
                raise ConflictError("tag_in_use_by_archived_entry", "Tag is used by archived material.")
            db.execute("""UPDATE entries SET revision = revision + 1, updated_at = ?
                          WHERE id IN (SELECT entry_id FROM entry_tags WHERE tag_id = ?)""",
                       (storage.timestamp(), row["id"]))
            db.execute("DELETE FROM tags WHERE id = ?", (row["id"],))
