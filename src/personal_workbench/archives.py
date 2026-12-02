import hashlib
import json
import os
import shutil
import sqlite3
import stat
from contextlib import closing
from errno import ENOSPC
from importlib.metadata import version as package_version
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from uuid import UUID, uuid4
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from .errors import ConflictError, UploadTooLarge, ValidationError, WorkbenchError
from .library import CHUNK, copy_bytes
from .storage import (
    DATABASE, SCHEMA_VERSION, Storage, execute_sql, incompatible, migrate, migration_sql,
    schema_version, timestamp, timezone_for,
)

COMPRESSED_LIMIT = 4 * 1024**3
EXTRACTED_LIMIT = 8 * 1024**3
MEMBER_LIMIT = 100_000
MANIFEST_LIMIT = 32 * 1024**2
ARCHIVE_FORMAT = 1


def invalid(message="Backup is malformed."):
    return ValidationError("invalid_backup", message)


def io_error(exc):
    code = "insufficient_space" if exc.errno == ENOSPC else "storage_error"
    return WorkbenchError(code, "Unable to complete backup or restore file operation.")


def metadata(path, count, digest):
    return {"path": path, "size_bytes": count, "sha256": digest}


def write_member(archive, path, source, limit):
    with archive.open(path, "w", force_zip64=True) as target, source.open("rb") as stream:
        size, digest = copy_bytes(stream, target, limit)
    return metadata(path, size, digest)


def object_path(record_id):
    if str(UUID(record_id)) != record_id:
        raise invalid("Invalid attachment ID.")
    return f"objects/{record_id}"


def build_archive(store, target):
    try:
        with TemporaryDirectory(dir=store.temp) as directory:
            staging = Path(directory)
            database = staging / DATABASE
            remaining = EXTRACTED_LIMIT
            with store.lock(), store.connect() as source, closing(sqlite3.connect(database)) as snapshot:
                source.backup(snapshot)
                db_version = schema_version(snapshot)
                if snapshot.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                    raise WorkbenchError("storage_corrupt", "Cannot back up an invalid database.")
                attachments = snapshot.execute("SELECT id, size_bytes, sha256 FROM attachments").fetchall()
                if len(attachments) + 2 > MEMBER_LIMIT:
                    raise UploadTooLarge()
                for record_id, expected_size, expected_hash in attachments:
                    object_path(record_id)
                    try:
                        with (store.objects / record_id).open("rb") as original, (staging / record_id).open("xb") as copy:
                            size, digest = copy_bytes(original, copy, remaining)
                    except FileNotFoundError as exc:
                        raise WorkbenchError("attachment_missing", "Attachment bytes are missing.", id=record_id) from exc
                    if (size, digest) != (expected_size, expected_hash):
                        raise WorkbenchError("attachment_corrupt", "Attachment checksum does not match.", id=record_id)
                    remaining -= size
            with ZipFile(target, "w", ZIP_DEFLATED, allowZip64=True) as archive:
                members = [write_member(archive, DATABASE, database, remaining)]
                members.extend(write_member(archive, object_path(row[0]), staging / row[0], row[1])
                               for row in attachments)
                remaining -= members[0]["size_bytes"]
                manifest = json.dumps({"format_version": ARCHIVE_FORMAT, "schema_version": db_version,
                                       "sdk_version": package_version("personal-workbench"),
                                       "created_at": timestamp(), "members": members}).encode("utf-8")
                if len(manifest) > min(remaining, MANIFEST_LIMIT):
                    raise UploadTooLarge()
                archive.writestr("manifest.json", manifest)
            if target.stat().st_size > COMPRESSED_LIMIT:
                raise UploadTooLarge()
    except OSError as exc:
        raise io_error(exc) from exc


def backup(store, destination):
    destination = Path(destination).absolute()
    if destination.exists():
        raise ConflictError("backup_exists", "Backup destination already exists.")
    temporary = None
    try:
        with NamedTemporaryFile(dir=destination.parent, delete=False) as pending:
            temporary = Path(pending.name)
        build_archive(store, temporary)
        os.link(temporary, destination)
        return destination
    except FileExistsError as exc:
        raise ConflictError("backup_exists", "Backup destination already exists.") from exc
    except OSError as exc:
        raise io_error(exc) from exc
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def unique_keys(items):
    result = dict(items)
    if len(result) != len(items):
        raise invalid("Duplicate manifest field.")
    return result


def inspect_archive(archive):
    members = archive.infolist()
    if len(members) > MEMBER_LIMIT or sum(item.file_size for item in members) > EXTRACTED_LIMIT:
        raise UploadTooLarge()
    infos = {}
    for item in members:
        name = item.filename
        mode = stat.S_IFMT(item.external_attr >> 16)
        if item.orig_filename != name or name in infos or item.is_dir() or mode not in (0, stat.S_IFREG):
            raise invalid("Unexpected or duplicate ZIP member.")
        infos[name] = item
    manifest_info = infos.get("manifest.json")
    if manifest_info is None or manifest_info.file_size > MANIFEST_LIMIT:
        raise invalid("Manifest missing or too large.")
    with archive.open(manifest_info) as source:
        raw = source.read(MANIFEST_LIMIT + 1)
    if len(raw) > MANIFEST_LIMIT:
        raise UploadTooLarge()
    manifest = json.loads(raw, object_pairs_hook=unique_keys)
    archive_format = manifest["format_version"]
    db_version = manifest["schema_version"]
    if type(archive_format) is not int or type(db_version) is not int:
        raise invalid("Invalid backup version.")
    if archive_format > ARCHIVE_FORMAT or db_version > SCHEMA_VERSION:
        raise incompatible()
    if archive_format != ARCHIVE_FORMAT or db_version < 1 or not isinstance(manifest["members"], list):
        raise invalid("Unsupported backup layout.")
    if not isinstance(manifest["sdk_version"], str) or not isinstance(manifest["created_at"], str):
        raise invalid("Invalid backup metadata.")
    expected = {"manifest.json"}
    for record in manifest["members"]:
        path = record["path"]
        if path != DATABASE and (not path.startswith("objects/") or object_path(path[8:]) != path):
            raise invalid("Unexpected backup path.")
        size, digest = record["size_bytes"], record["sha256"]
        if path in expected or path not in infos or type(size) is not int or size != infos[path].file_size:
            raise invalid("Backup members do not match the manifest.")
        if not isinstance(digest, str) or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise invalid("Invalid checksum.")
        expected.add(path)
    if expected != set(infos) or DATABASE not in expected:
        raise invalid("Backup members do not match the manifest.")
    return manifest, len(raw)


def validate_database(store, db_version, members):
    with closing(sqlite3.connect(":memory:")) as reference:
        for index in range(db_version):
            execute_sql(reference, migration_sql(index))
        reference_schema = reference.execute("SELECT type, name, sql FROM sqlite_schema ORDER BY type, name").fetchall()
    with closing(sqlite3.connect(store.database.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA trusted_schema = OFF")
        actual = db.execute("SELECT type, name, sql FROM sqlite_schema ORDER BY type, name").fetchall()
        if schema_version(db) != db_version or actual != reference_schema:
            raise invalid("Database schema does not match its declared version.")
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():
            raise invalid("Database integrity check failed.")
        settings = db.execute("SELECT timezone FROM settings WHERE id = 1").fetchone()
        if not settings:
            raise invalid("Database settings are missing.")
        try:
            timezone_for(settings[0])
        except ValidationError as exc:
            raise invalid("Database timezone is invalid.") from exc
        expected = {object_path(row[0]): (row[1], row[2]) for row in
                    db.execute("SELECT id, size_bytes, sha256 FROM attachments")}
        if expected != members:
            raise invalid("Attachments do not match the database.")


def restore(source, *, into):
    parent = Path(into).expanduser().resolve()
    workspace_id = str(uuid4())
    store = Storage(parent / f"workbench-{workspace_id}")
    created = False
    try:
        parent.mkdir(parents=True, exist_ok=True)
        # Stage first so an interrupted upload cannot be mistaken for a workspace.
        with TemporaryDirectory(dir=parent) as staging:
            pending = Path(staging) / "restore.zip"
            with pending.open("xb") as target:
                if isinstance(source, (str, os.PathLike)):
                    with Path(source).open("rb") as stream:
                        copy_bytes(stream, target, COMPRESSED_LIMIT)
                else:
                    copy_bytes(source, target, COMPRESSED_LIMIT)
            with ZipFile(pending) as archive:
                manifest, manifest_size = inspect_archive(archive)
                store.root.mkdir()
                created = True
                with store.lock():
                    store.mark("restoring", workspace_id)
                    store.objects.mkdir()
                    store.temp.mkdir()
                    remaining = EXTRACTED_LIMIT - manifest_size
                    objects = {}
                    for member in manifest["members"]:
                        path = member["path"]
                        with archive.open(path) as stream, (store.root / path).open("xb") as target:
                            size, digest = copy_bytes(stream, target, min(remaining, member["size_bytes"]))
                        if (size, digest) != (member["size_bytes"], member["sha256"]):
                            raise invalid("Backup checksum does not match.")
                        remaining -= size
                        if path != DATABASE:
                            objects[path] = (size, digest)
                    validate_database(store, manifest["schema_version"], objects)
                    if manifest["schema_version"] < SCHEMA_VERSION:
                        with store.connect() as db:
                            migrate(db)
                        validate_database(store, SCHEMA_VERSION, objects)
                    store.mark("ready", workspace_id)
        return store.root
    except (BadZipFile, ValueError, KeyError, AttributeError, TypeError, RuntimeError, sqlite3.Error,
            OverflowError, NotImplementedError) as exc:
        raise invalid() from exc
    except OSError as exc:
        raise io_error(exc) from exc
    finally:
        if created and not is_ready(store):
            shutil.rmtree(store.root, ignore_errors=True)


def is_ready(store):
    try:
        return json.loads(store.marker.read_text(encoding="utf-8")).get("state") == "ready"
    except (OSError, ValueError):
        return False
