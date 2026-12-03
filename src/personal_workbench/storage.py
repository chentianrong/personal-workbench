import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import portalocker
from platformdirs import user_data_path
from tzlocal import get_localzone_name

from .errors import ConflictError, StorageBusy, ValidationError, WorkbenchError

DATABASE = "workbench.sqlite3"
FORMAT_VERSION = 1
BUSY_SECONDS = 5
MIGRATIONS = ("001_initial.sql",)
SCHEMA_VERSION = len(MIGRATIONS)


def now():
    return datetime.now(UTC)


def timestamp():
    return now().isoformat(timespec="microseconds").replace("+00:00", "Z")


def timezone_for(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (TypeError, ValueError, ZoneInfoNotFoundError) as exc:
        raise ValidationError("invalid_timezone", "Enter a valid IANA timezone.", field="timezone") from exc


def initial_timezone():
    try:
        return timezone_for(get_localzone_name()).key
    except (OSError, ValueError, ValidationError):
        return "UTC"


def resolve_directory(path):
    if path is None:
        path = os.environ.get("PERSONAL_WORKBENCH_DATA_DIR") or user_data_path(
            "personal-workbench", appauthor=False,
        )
    return Path(path).expanduser().resolve()


def migration_sql(index):
    return files("personal_workbench").joinpath("migrations", MIGRATIONS[index]).read_text("utf-8")


def execute_sql(db, script):
    statement = ""
    for line in script.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            db.execute(statement)
            statement = ""
    if statement.strip():
        raise WorkbenchError("invalid_migration", "Incomplete migration SQL.")


def schema_version(db):
    return db.execute("PRAGMA user_version").fetchone()[0]


def incompatible():
    return ConflictError("schema_incompatible", "Database or workspace requires a newer SDK.")


def migrate(db):
    version = schema_version(db)
    if version > SCHEMA_VERSION:
        raise incompatible()
    for index in range(version, SCHEMA_VERSION):
        db.execute("BEGIN IMMEDIATE")
        try:
            execute_sql(db, migration_sql(index))
            if index == 0:
                db.execute("INSERT INTO settings VALUES (1, ?, 1)", (initial_timezone(),))
            if db.execute("PRAGMA foreign_key_check").fetchone():
                raise WorkbenchError("invalid_migration", "Migration produced invalid references.")
            db.execute(f"PRAGMA user_version = {index + 1}")
            db.commit()
        except BaseException:
            db.rollback()
            raise


class Storage:
    def __init__(self, root: Path):
        self.root = root
        self.database = root / DATABASE
        self.objects = root / "objects"
        self.temp = root / "tmp"
        self.marker = root / "workspace.json"

    def mark(self, state, workspace_id):
        pending = self.root / f".workspace-{uuid4()}.tmp"
        try:
            with pending.open("x", encoding="utf-8") as stream:
                json.dump({"format_version": FORMAT_VERSION, "id": workspace_id, "state": state}, stream)
                stream.flush()
                os.fsync(stream.fileno())
            pending.replace(self.marker)
        finally:
            pending.unlink(missing_ok=True)

    def metadata(self):
        try:
            marker = json.loads(self.marker.read_text(encoding="utf-8"))
            workspace_id = marker["id"]
            state = marker["state"]
            if not isinstance(workspace_id, str) or (state != "restoring" and str(UUID(workspace_id)) != workspace_id):
                raise ValueError
            if marker["format_version"] != FORMAT_VERSION:
                raise incompatible()
        except (ValueError, KeyError, TypeError) as exc:
            raise WorkbenchError("storage_corrupt", "Invalid workspace metadata.") from exc
        if state not in ("ready", "initializing", "restoring") or (
            state == "ready" and not self.database.is_file()
        ):
            raise WorkbenchError("storage_corrupt", "Workspace is missing required data.")
        return workspace_id, state

    def initialize(self):
        self.root.mkdir(parents=True, exist_ok=True)
        with self.lock():
            if self.marker.exists():
                workspace_id, state = self.metadata()
                if state == "restoring":
                    raise ConflictError("workspace_not_ready", "Restored workspace is not ready.")
            else:
                if self.database.exists():
                    raise WorkbenchError("storage_corrupt", "Workspace metadata is missing.")
                workspace_id = str(uuid4())
                self.mark("initializing", workspace_id)
                state = "initializing"
            self.objects.mkdir(exist_ok=True)
            self.temp.mkdir(exist_ok=True)
            with self.connect(create=state == "initializing") as db:
                version = schema_version(db)
                if version > SCHEMA_VERSION:
                    raise incompatible()
                if state == "ready" and version < 1:
                    raise WorkbenchError("storage_corrupt", "Workspace database has no schema.")
                db.execute("PRAGMA journal_mode = WAL")
                migrate(db)
                if not db.execute("SELECT 1 FROM settings WHERE id = 1").fetchone():
                    raise WorkbenchError("storage_corrupt", "Workspace settings are missing.")
                self.collect_objects(db)
            if state != "ready":
                self.mark("ready", workspace_id)

    def collect_objects(self, db):
        referenced = {row[0] for row in db.execute("SELECT id FROM attachments")}
        for path in self.objects.iterdir():
            if path.name not in referenced and path.is_file():
                self.remove_object(path.name)

    def remove_object(self, name):
        try:
            if str(UUID(name)) == name:
                (self.objects / name).unlink(missing_ok=True)
        except (ValueError, OSError):
            pass

    @contextmanager
    def lock(self):
        try:
            with portalocker.Lock(self.root / "workbench.lock", mode="a", timeout=BUSY_SECONDS):
                yield
        except portalocker.exceptions.LockException as exc:
            raise StorageBusy() from exc

    @contextmanager
    def connect(self, *, create=False):
        uri = self.database.as_uri() + ("?mode=rwc" if create else "?mode=rw")
        try:
            db = sqlite3.connect(uri, uri=True, isolation_level=None, timeout=BUSY_SECONDS)
            try:
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA foreign_keys = ON")
                db.execute("PRAGMA synchronous = FULL")
                db.execute("PRAGMA trusted_schema = OFF")
                yield db
            finally:
                db.close()
        except sqlite3.OperationalError as exc:
            if (getattr(exc, "sqlite_errorcode", 0) & 255) in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}:
                raise StorageBusy() from exc
            raise WorkbenchError("storage_error", "Unable to access workspace database.") from exc
        except sqlite3.IntegrityError:
            raise
        except sqlite3.DatabaseError as exc:
            raise WorkbenchError("storage_corrupt", "Workspace database is invalid.") from exc

    @contextmanager
    def read(self):
        with self.connect() as db:
            db.execute("BEGIN")
            yield db

    @contextmanager
    def write(self):
        with self.lock(), self.transaction() as db:
            yield db

    @contextmanager
    def transaction(self):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise
