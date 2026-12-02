import hashlib
import mimetypes
import os
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryFile
from uuid import uuid4

from .errors import NotFoundError, UploadTooLarge, ValidationError, WorkbenchError
from .models import Attachment, Page, SearchResult
from .resources import choice, ensure_project, folded, identifier, paginate, string
from .storage import timestamp

ATTACHMENT_LIMIT = 100 * 1024 * 1024
CHUNK = 1024 * 1024


def copy_bytes(source, target, limit):
    count = 0
    digest = hashlib.sha256()
    while chunk := source.read(CHUNK):
        if not isinstance(chunk, bytes):
            raise ValidationError("invalid_file", "Expected a binary stream.")
        count += len(chunk)
        if count > limit:
            raise UploadTooLarge()
        digest.update(chunk)
        target.write(chunk)
    return count, digest.hexdigest()


class Attachments:
    def __init__(self, store):
        self.store = store

    def _entry(self, db, kind, entry_id):
        row = db.execute("SELECT * FROM entries WHERE kind = ? AND id = ?",
                         (choice(kind, ("note", "bookmark"), "kind"), identifier(entry_id))).fetchone()
        if row is None:
            raise NotFoundError()
        return row

    def _row(self, db, attachment_id):
        row = db.execute("""SELECT a.*, e.project_id FROM attachments a
                            JOIN entries e ON e.id = a.entry_id WHERE a.id = ?""",
                         (identifier(attachment_id),)).fetchone()
        if row is None:
            raise NotFoundError()
        return row

    def upload(self, kind, entry_id, source, *, filename=None, media_type=None) -> Attachment:
        if isinstance(source, (str, os.PathLike)):
            path = Path(source)
            with path.open("rb") as stream:
                return self.upload(kind, entry_id, stream, filename=filename or path.name, media_type=media_type)
        filename = string(filename, "filename", limit=1024)
        if not filename.strip() or any(ord(c) < 32 or c in "/\\" for c in filename):
            raise ValidationError("invalid_filename", "Expected a filename without path separators.")
        media_type = string(media_type or mimetypes.guess_type(filename)[0] or "application/octet-stream",
                            "media_type", limit=256)
        attachment_id = str(uuid4())
        pending = None
        try:
            with NamedTemporaryFile(dir=self.store.temp, delete=False) as target:
                pending = Path(target.name)
                size, digest = copy_bytes(source, target, ATTACHMENT_LIMIT)
                target.flush()
                os.fsync(target.fileno())
            with self.store.lock():
                try:
                    with self.store.transaction() as db:
                        row = self._entry(db, kind, entry_id)
                        ensure_project(db, row["project_id"])
                        pending.replace(self.store.objects / attachment_id)
                        model = Attachment(id=attachment_id, entry_id=row["id"], filename=filename,
                                           media_type=media_type, size_bytes=size, sha256=digest,
                                           created_at=timestamp())
                        db.execute("INSERT INTO attachments VALUES (?, ?, ?, ?, ?, ?, ?)",
                                   tuple(model.model_dump(mode="json").values()))
                except BaseException:
                    with self.store.connect() as db:
                        if not db.execute("SELECT 1 FROM attachments WHERE id = ?", (attachment_id,)).fetchone():
                            self.store.remove_object(attachment_id)
                    raise
            return model
        finally:
            if pending is not None:
                pending.unlink(missing_ok=True)

    def list(self, kind, entry_id, *, offset=0, limit=50) -> Page[Attachment]:
        with self.store.read() as db:
            row = self._entry(db, kind, entry_id)
            return paginate(db, "attachments r", ["r.entry_id = ?"], [row["id"]],
                            "r.created_at DESC, r.id ASC", offset, limit, lambda item: Attachment(**dict(item)))

    def get(self, attachment_id) -> Attachment:
        with self.store.read() as db:
            return Attachment(**dict(self._row(db, attachment_id)))

    def open(self, attachment_id):
        return self.download(attachment_id)[1]

    def download(self, attachment_id):
        with self.store.lock(), self.store.read() as db:
            row = self._row(db, attachment_id)
            target = TemporaryFile(dir=self.store.temp)
            try:
                with (self.store.objects / row["id"]).open("rb") as source:
                    size, digest = copy_bytes(source, target, max(ATTACHMENT_LIMIT, row["size_bytes"]))
                if (size, digest) != (row["size_bytes"], row["sha256"]):
                    raise WorkbenchError("attachment_corrupt", "Attachment checksum does not match.", id=row["id"])
                target.seek(0)
                return Attachment(**dict(row)), target
            except FileNotFoundError as exc:
                target.close()
                raise WorkbenchError("attachment_missing", "Attachment bytes are missing.", id=row["id"]) from exc
            except BaseException:
                target.close()
                raise

    def delete(self, attachment_id):
        with self.store.lock():
            with self.store.transaction() as db:
                row = self._row(db, attachment_id)
                ensure_project(db, row["project_id"])
                db.execute("DELETE FROM attachments WHERE id = ?", (row["id"],))
            self.store.remove_object(row["id"])


SEARCH_SOURCE = """(
    SELECT id, 'project' AS kind, name AS title, NULL AS project_id,
           name AS project_name, updated_at, archived_at IS NOT NULL AS archived,
           search_name AS text1, search_description AS text2, '' AS text3
    FROM projects
    UNION ALL
    SELECT t.id, 'task', t.title, t.project_id, p.name, t.updated_at,
           t.status = 'done' OR p.archived_at IS NOT NULL,
           t.search_title, t.search_description, ''
    FROM tasks t LEFT JOIN projects p ON p.id = t.project_id
    UNION ALL
    SELECT e.id, e.kind, e.title, e.project_id, p.name, e.updated_at, p.archived_at IS NOT NULL,
           e.search_title, e.search_body, e.search_url
    FROM entries e LEFT JOIN projects p ON p.id = e.project_id
) r"""
TAG_SEARCH = "SELECT 1 FROM entry_tags et JOIN tags tg ON tg.id = et.tag_id WHERE et.entry_id = r.id"


def search(db, query, *, kind=None, project_id=None, tag_id=None, include_archived=False,
           offset=0, limit=50) -> Page[SearchResult]:
    words = tuple(dict.fromkeys(folded(string(query, "q", trim=True, limit=4096)).split()))
    where, params = [], []
    if kind is not None:
        where.append("r.kind = ?")
        params.append(choice(kind, ("project", "task", "note", "bookmark"), "kind"))
    if project_id is not None:
        project_id = identifier(project_id, "project_id")
        where.append("(r.project_id = ? OR (r.kind = 'project' AND r.id = ?))")
        params.extend((project_id, project_id))
    if tag_id is not None:
        where.append(f"EXISTS ({TAG_SEARCH} AND et.tag_id = ?)")
        params.append(identifier(tag_id, "tag_id"))
    if not include_archived:
        where.append("r.archived = 0")
    # A compact JSON parameter keeps the search bounded by the SQLite expression depth.
    import json
    where.append(f"""NOT EXISTS (SELECT 1 FROM json_each(?) word
                      WHERE instr(r.text1, word.value) = 0 AND instr(r.text2, word.value) = 0
                        AND instr(r.text3, word.value) = 0
                        AND NOT EXISTS ({TAG_SEARCH} AND instr(tg.normalized_name, word.value) > 0))""")
    params.append(json.dumps(words))
    return paginate(db, SEARCH_SOURCE, where, params, "r.updated_at DESC, r.id ASC",
                    offset, limit, lambda row: SearchResult(**dict(row)))
