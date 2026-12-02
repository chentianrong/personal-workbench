import sqlite3
from datetime import UTC, datetime

import pytest

from personal_workbench import RevisionConflict, StorageBusy, ValidationError, Workbench, WorkbenchError
from personal_workbench import storage, workbench


def test_directory_and_reopen(tmp_path, monkeypatch):
    monkeypatch.setenv("PERSONAL_WORKBENCH_DATA_DIR", str(tmp_path / "environment"))
    chosen = tmp_path / "空 格"
    wb = Workbench.open(chosen)
    assert wb.data_dir == chosen
    assert Workbench.open().data_dir == tmp_path / "environment"
    wb.settings.update(timezone="Asia/Shanghai", expected_revision=1)
    assert Workbench.open(chosen).settings.get().timezone == "Asia/Shanghai"
    with wb._storage.connect() as db:
        assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert db.execute("PRAGMA synchronous").fetchone()[0] == 2
        assert db.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("INSERT INTO entry_tags VALUES ('entry', 'tag')")


def test_settings_revisions_and_clock(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "get_localzone_name", lambda: "Invalid/Zone")
    monkeypatch.setattr(workbench, "now", lambda: datetime(2026, 1, 1, 22, tzinfo=UTC))
    with Workbench.open(tmp_path) as first, Workbench.open(tmp_path) as second:
        assert first.settings.get().timezone == "UTC"
        assert first.settings.get().today.day == 1
        assert first.settings.update(timezone="Asia/Shanghai", expected_revision=1).today.day == 2
        with pytest.raises(RevisionConflict) as conflict:
            second.settings.update(timezone="UTC", expected_revision=1)
        assert conflict.value.details["current_revision"] == 2
        with pytest.raises(ValidationError):
            second.settings.update(timezone="Invalid/Zone", expected_revision=2)


def test_restore_marker_and_new_schema(tmp_path):
    pending = storage.Storage(tmp_path / "restore")
    pending.root.mkdir()
    pending.mark("restoring", "pending")
    with pytest.raises(WorkbenchError, match="not ready"):
        Workbench.open(pending.root)
    wb = Workbench.open(tmp_path / "ready")
    with wb._storage.connect() as db:
        db.execute("PRAGMA user_version = 999")
    with pytest.raises(WorkbenchError) as unsupported:
        Workbench.open(wb.data_dir)
    assert unsupported.value.code == "schema_incompatible"


def test_migration_rolls_back_and_retries(tmp_path, monkeypatch):
    original = storage.migration_sql
    monkeypatch.setattr(storage, "migration_sql", lambda _: "CREATE TABLE partial (n INT);\nINVALID SQL;")
    with pytest.raises(WorkbenchError):
        Workbench.open(tmp_path)
    with sqlite3.connect(tmp_path / storage.DATABASE) as db:
        assert storage.schema_version(db) == 0
        assert not db.execute("SELECT 1 FROM sqlite_schema WHERE name='partial'").fetchone()
    monkeypatch.setattr(storage, "migration_sql", original)
    assert Workbench.open(tmp_path).settings.get().schema_version == 1


def test_write_lock_timeout(tmp_path, monkeypatch):
    wb = Workbench.open(tmp_path)
    monkeypatch.setattr(storage, "BUSY_SECONDS", 0)
    with wb._storage.lock(), pytest.raises(StorageBusy):
        wb.settings.update(timezone="UTC", expected_revision=1)
