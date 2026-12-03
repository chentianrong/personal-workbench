from os import PathLike
from .archives import backup, restore

from .models import Settings
from .library import Attachments, search
from .resources import UNSET, Entries, Projects, Tags, Tasks, check_revision
from .storage import SCHEMA_VERSION, Storage, now, resolve_directory, timezone_for


class WorkspaceSettings:
    def __init__(self, storage: Storage):
        self.storage = storage

    def _model(self, row) -> Settings:
        return Settings(
            timezone=row["timezone"], revision=row["revision"],
            today=now().astimezone(timezone_for(row["timezone"])).date(),
            data_dir=str(self.storage.root), schema_version=SCHEMA_VERSION,
        )

    def get(self) -> Settings:
        with self.storage.read() as db:
            return self._model(db.execute("SELECT * FROM settings WHERE id = 1").fetchone())

    def update(self, *, timezone=UNSET, expected_revision: int) -> Settings:
        if timezone is not UNSET:
            timezone_for(timezone)
        with self.storage.write() as db:
            current = db.execute("SELECT revision FROM settings WHERE id = 1").fetchone()[0]
            check_revision(current, expected_revision)
            if timezone is not UNSET:
                db.execute("UPDATE settings SET timezone = ?, revision = revision + 1 WHERE id = 1", (timezone,))
            return self._model(db.execute("SELECT * FROM settings WHERE id = 1").fetchone())


class Workbench:
    def __init__(self, storage: Storage):
        self._storage = storage
        self.data_dir = storage.root
        self.id = storage.metadata()[0]
        self.settings = WorkspaceSettings(storage)
        self.projects = Projects(storage)
        self.tasks = Tasks(storage)
        self.notes = Entries(storage, "note")
        self.bookmarks = Entries(storage, "bookmark")
        self.tags = Tags(storage)
        self.attachments = Attachments(storage)

    def search(self, query: str, **filters):
        with self._storage.read() as db:
            return search(db, query, **filters)

    def backup(self, destination: str | PathLike):
        return backup(self._storage, destination)

    @staticmethod
    def restore(source, *, into: str | PathLike):
        return restore(source, into=into)

    @classmethod
    def open(cls, data_dir: str | PathLike | None = None) -> "Workbench":
        storage = Storage(resolve_directory(data_dir))
        storage.initialize()
        return cls(storage)

    def __enter__(self) -> "Workbench":
        return self

    def __exit__(self, *_exc) -> None:
        pass
