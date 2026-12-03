"""Commands for managing a local ProCat workspace."""

import argparse
import hashlib
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from string import Template
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from procat_client import (
    RESOURCES, ProCatError, connect, directory, preview_workspace, sdk_restore,
    workspace_needs_confirmation,
)


STATUS = {"未开始": "todo", "进行中": "in_progress", "已完成": "done"}
PRIORITY = {"无": "none", "低": "low", "中": "medium", "高": "high"}
TASK_FIELDS = {"title", "description", "status", "priority", "project_id", "due_date"}


def object_arg(value):
    if value.startswith("@"):
        value = Path(value[1:]).expanduser().read_text(encoding="utf-8-sig")
    result = json.loads(value)
    if not isinstance(result, dict):
        raise ValueError("Expected a JSON object.")
    return result


def task_values(values):
    result = dict(values)
    for field, aliases in (("status", STATUS), ("priority", PRIORITY)):
        if isinstance(result.get(field), str):
            result[field] = aliases.get(result[field], result[field])
    return result


def record_path(resource, identifier):
    return f"/{resource}/{UUID(identifier)}"


def read(client, path, query=None):
    return client.request("GET", path, query=query)[0]


def records(client, path, query):
    query = dict(query)
    seen = set()
    while True:
        page = read(client, path, query)
        for item in page["items"]:
            key = (item.get("kind"), item["id"])
            if key not in seen:
                seen.add(key)
                yield item
        offset = page["next_offset"]
        if offset is None:
            return
        if offset <= query.get("offset", 0):
            raise ProCatError("invalid_page", "The server did not advance the page offset.")
        query["offset"] = offset


def all_records(client, path, query):
    if "offset" in query:
        raise ProCatError("partial_scope", "Use --page to request a single page with an offset.")
    return list(records(client, path, query))


def matches(item, conditions):
    return all(item.get(field) in value if isinstance(value, list) else item.get(field) == value
               for field, value in conditions.items())


def resolve(client, resource, name, query):
    field = "name" if resource in ("projects", "tags") else "title"
    candidates = [item for item in all_records(client, "/" + resource, query) if item[field] == name]
    status = "not_found" if not candidates else "unique" if len(candidates) == 1 else "ambiguous"
    return {"match": status, "items": candidates}


def versioned(client, method, path, *, changes=None, revision=None, baseline=None, check=None, watch=()):
    parent = path.rsplit("/", 1)[0] if watch else path
    current, token = client.request("GET", parent)
    if revision is not None and current["revision"] != revision:
        raise ProCatError("revision_conflict", "The record has changed.", details={"current": current})
    watched = set(changes or ()) | set(watch)
    if baseline is not None and any(current.get(key) != baseline.get(key) for key in watched):
        raise ProCatError("revision_conflict", "A requested field changed.", details={"current": current})
    if check is not None and not check(current):
        raise ProCatError("no_longer_matches", "The record no longer matches the requested scope.")
    if changes and all(current.get(key) == value for key, value in changes.items()):
        return current, False

    def send(expected):
        if not expected:
            raise ProCatError("revision_missing", "The resource response has no revision token.")
        return client.request(method, path, body=changes, revision=expected)[0]

    def try_send(expected):
        try:
            return send(expected), True
        except ProCatError as exc:
            if exc.code != "result_unknown":
                raise
            try:
                latest = read(client, parent)
            except ProCatError as inspect_error:
                latest = {"lookup_error": inspect_error.as_dict()}
            raise ProCatError(exc.code, str(exc), details={"current": latest}) from exc

    try:
        return try_send(token)
    except ProCatError as exc:
        if exc.code != "revision_conflict":
            raise
        latest, new_token = client.request("GET", parent)
        if (method == "DELETE" or any(current.get(key) != latest.get(key) for key in watched)
                or (check is not None and not check(latest))):
            raise ProCatError(exc.code, str(exc), details={"current": latest}) from exc
        return try_send(new_token)


def create(client, resource, values):
    path = "/" + resource
    try:
        return client.request("POST", path, body=values)[0]
    except ProCatError as exc:
        if exc.code != "result_unknown":
            raise
        field = "name" if resource in ("projects", "tags") else "title"
        query = {}
        if resource != "tags":
            query["include_archived"] = True
        if resource not in ("projects", "tags") and values.get("project_id"):
            query["project_id"] = values["project_id"]
        try:
            candidates = resolve(client, resource, str(values.get(field, "")).strip(), query)
        except ProCatError as lookup_error:
            candidates = {"lookup_error": lookup_error.as_dict()}
        raise ProCatError(exc.code, str(exc), details={"recheck": candidates}) from exc


def task_in_scope(client, task, query, where, today):
    conditions = {key: query[key] for key in ("project_id", "status", "priority") if query.get(key) is not None}
    if not matches(task, conditions) or not matches(task, where):
        return False
    due = task["due_date"]
    if query.get("due_from") and (not due or due < query["due_from"]):
        return False
    if query.get("due_to") and (not due or due > query["due_to"]):
        return False
    view = query.get("view", "all")
    project = task["project_id"]
    if view == "inbox" and project is not None:
        return False
    if view in ("today", "overdue"):
        if task["status"] == "done" or not due or (due != today if view == "today" else due >= today):
            return False
    if project and (not query.get("include_archived") or view in ("today", "overdue")):
        return read(client, record_path("projects", project))["archived_at"] is None
    return True


def batch_update(client, settings, query, where, changes):
    if not changes or changes.keys() - TASK_FIELDS:
        raise ProCatError("invalid_fields", "Specify one or more editable task fields.")
    if where.keys() - (TASK_FIELDS | {"id", "completed_at", "created_at", "updated_at", "revision"}):
        raise ProCatError("invalid_fields", "The --where object contains an unknown task field.")
    candidates = [item for item in all_records(client, "/tasks", query) if matches(item, where)]
    result = {"updated": [], "skipped": [], "failed": []}

    def check(item):
        return task_in_scope(client, item, query, where, settings["today"])

    for item in candidates:
        summary = {"id": item["id"], "title": item["title"]}
        try:
            current, changed = versioned(client, "PATCH", record_path("tasks", item["id"]),
                                         changes=changes, baseline=item, check=check)
            if changed:
                result["updated"].append(current)
            else:
                result["skipped"].append({**summary, "reason": "already_matches"})
        except ProCatError as exc:
            if exc.code in ("no_longer_matches", "not_found"):
                result["skipped"].append({**summary, "reason": exc.code})
            else:
                result["failed"].append({**summary, "error": exc.as_dict()})
    return result


def weekly(client, settings, week):
    today = date.fromisoformat(settings["today"])
    anchor = week or today
    start = anchor - timedelta(days=anchor.weekday())
    end = start + timedelta(days=6)
    tz = ZoneInfo(settings["timezone"])
    active = all_records(client, "/tasks", {"status": "in_progress"})
    overdue = all_records(client, "/tasks", {"view": "overdue"})
    completed = []
    for item in records(client, "/tasks", {"status": "done", "include_archived": True}):
        timestamp = datetime.fromisoformat(item["completed_at"])
        if start <= timestamp.astimezone(tz).date() <= end:
            completed.append(item)

    def bullets(items, field):
        lines = []
        for item in items:
            title = " ".join(item["title"].split())
            stamp = item.get(field)
            if field == "completed_at":
                stamp = datetime.fromisoformat(stamp).astimezone(tz).date().isoformat()
            extra = f"（{stamp}）" if stamp else ""
            lines.append(f"- {title}{extra}")
        return "\n".join(lines) or "无"

    template = Path(__file__).resolve().parents[1] / "assets" / "weekly-review.md"
    title = f"ProCat 周回顾｜{start} 至 {end}"
    body = Template(template.read_text(encoding="utf-8")).substitute(
        start=start, end=end, today=today, timezone=settings["timezone"],
        in_progress=bullets(active, "due_date"), overdue=bullets(overdue, "due_date"),
        completed=bullets(completed, "completed_at"),
    )
    return {"title": title, "body": body, "start": start.isoformat(), "end": end.isoformat(),
            "timezone": settings["timezone"]}


def upload(client, path, source):
    with source.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    try:
        return client.request("POST", path, source=source)[0]
    except ProCatError as exc:
        if exc.code != "result_unknown":
            raise
        try:
            candidates = [entry for entry in records(client, path, {}) if entry["sha256"] == digest]
        except ProCatError as lookup_error:
            candidates = {"lookup_error": lookup_error.as_dict()}
        raise ProCatError(exc.code, str(exc), details={"recheck": candidates}) from exc


def restored(data_dir):
    return {"data_dir": str(data_dir), "launch_args": ["personal-workbench", "serve", "--data-dir", str(data_dir)]}


def http_restore(client, settings, source):
    parent = directory(settings["data_dir"]).parent / "personal-workbench-restores"
    initial = set(parent.glob("*/workspace.json"))
    try:
        result, _ = client.request("POST", "/restores", source=source)
    except ProCatError as exc:
        if exc.code != "result_unknown":
            raise
        candidates = sorted(str(path.parent) for path in set(parent.glob("*/workspace.json")) - initial)
        raise ProCatError(exc.code, str(exc), details={"restore_parent": str(parent),
                                                       "candidate_directories": candidates}) from exc
    return restored(result["data_dir"])


def parser():
    root = argparse.ArgumentParser(description="Manage a local ProCat workspace.")
    root.add_argument("--url")
    root.add_argument("--data-dir")
    root.add_argument("--offline", action="store_true")
    commands = root.add_subparsers(dest="command", required=True)
    commands.add_parser("status")
    for name in ("list", "resolve", "get", "create", "update", "delete"):
        command = commands.add_parser(name)
        command.add_argument("resource", choices=RESOURCES)
        if name in ("get", "update", "delete"):
            command.add_argument("id")
        if name == "resolve":
            command.add_argument("name")
        if name in ("list", "resolve"):
            command.add_argument("--query", type=object_arg, default={})
        if name == "list":
            command.add_argument("--page", action="store_true")
        if name in ("create", "update"):
            command.add_argument("--json", dest="values", type=object_arg, required=True)
        if name in ("update", "delete"):
            command.add_argument("--revision", type=int, required=True)
    for name in ("archive", "restore-project", "timezone"):
        command = commands.add_parser(name)
        command.add_argument("id" if name != "timezone" else "name")
        command.add_argument("--revision", type=int, required=True)
    command = commands.add_parser("batch-update")
    command.add_argument("--query", type=object_arg, required=True)
    command.add_argument("--where", type=object_arg, default={})
    command.add_argument("--json", dest="values", type=object_arg, required=True)
    command = commands.add_parser("search")
    command.add_argument("keyword")
    command.add_argument("--query", type=object_arg, default={})
    for name in ("attachments", "upload"):
        command = commands.add_parser(name)
        command.add_argument("resource", choices=("notes", "bookmarks"))
        command.add_argument("id")
        if name == "upload":
            command.add_argument("source", type=directory)
    for name in ("attachment", "download", "delete-attachment"):
        command = commands.add_parser(name)
        command.add_argument("id")
        if name == "download":
            command.add_argument("destination", type=directory)
    commands.add_parser("backup").add_argument("destination", type=directory)
    command = commands.add_parser("restore-workspace")
    command.add_argument("source", type=directory)
    command.add_argument("--into", type=directory)
    command = commands.add_parser("weekly")
    command.add_argument("--week", type=date.fromisoformat)
    command.add_argument("--save", action="store_true")
    return root


def run(args):
    command = args.command
    if args.url and args.offline:
        raise ProCatError("conflicting_options", "Use either --url or --offline.")
    if command == "restore-workspace" and args.into:
        return restored(sdk_restore(args.source, args.into))
    write = command in {
        "create", "update", "delete", "archive", "restore-project", "timezone", "batch-update",
        "upload", "delete-attachment", "backup", "restore-workspace",
    } or (command == "weekly" and args.save)
    client, settings, _ = connect(args.url, args.data_dir, args.offline, write=write)
    if command == "status":
        path = directory(settings["data_dir"])
        return {**settings, "mode": client.mode, "url": client.url,
                "preview": preview_workspace(path),
                "confirmation_required": not (args.url or args.data_dir) and (
                    workspace_needs_confirmation(path) if client.mode == "http"
                    else preview_workspace(path)
                )}
    if command == "timezone":
        return versioned(client, "PATCH", "/settings", changes={"timezone": args.name}, revision=args.revision)[0]
    if command == "weekly":
        report = weekly(client, settings, args.week)
        if args.save:
            report["note"] = create(client, "notes", {"title": report["title"], "body": report["body"]})
        return report
    if command == "search":
        return all_records(client, "/search", {**args.query, "q": args.keyword})
    if command == "batch-update":
        where = {key: [task_values({key: entry})[key] for entry in value] if isinstance(value, list) else value
                 for key, value in args.where.items()}
        return batch_update(client, settings, task_values(args.query), task_values(where), task_values(args.values))
    if command == "restore-workspace":
        if client.mode != "http":
            raise ProCatError("restore_parent_required", "Offline restore requires --into.")
        return http_restore(client, settings, args.source)
    if command == "backup":
        if args.destination.exists():
            raise ProCatError("destination_exists", "The output file already exists.")
        return client.request("POST", "/backups", destination=args.destination)[0]
    if command in ("archive", "restore-project"):
        action = "archive" if command == "archive" else "restore"
        path = record_path("projects", args.id) + "/" + action
        return versioned(client, "POST", path, revision=args.revision, watch=("archived_at",))[0]
    if command in ("attachment", "download", "delete-attachment"):
        path = record_path("attachments", args.id)
        if command == "attachment":
            return read(client, path)
        if command == "download":
            return client.request("GET", path + "/content", destination=args.destination)[0]
        client.request("DELETE", path)
        return {"deleted": args.id}
    resource = args.resource
    path = record_path(resource, args.id) if hasattr(args, "id") else "/" + resource
    if command == "attachments":
        return all_records(client, path + "/attachments", {})
    if command == "upload":
        return upload(client, path + "/attachments", args.source)
    if command == "get":
        return read(client, path)
    if command in ("list", "resolve"):
        query = task_values(args.query) if resource == "tasks" else args.query
        if command == "resolve":
            return resolve(client, resource, args.name, query)
        return read(client, path, query) if args.page else all_records(client, path, query)
    if command == "delete":
        versioned(client, "DELETE", path, revision=args.revision)
        return {"deleted": args.id}
    values = task_values(args.values) if resource == "tasks" else args.values
    if command == "create":
        return create(client, resource, values)
    return versioned(client, "PATCH", path, changes=values, revision=args.revision)[0]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    try:
        args = parser().parse_args()
        result = run(args)
    except ProCatError as exc:
        print(json.dumps({"error": exc.as_dict()}, ensure_ascii=False), file=sys.stderr)
        return 1
    except ZoneInfoNotFoundError:
        print('{"error":{"code":"timezone_data_missing","message":"Install IANA timezone data or use the ProCat SDK interpreter."}}',
              file=sys.stderr)
        return 1
    except (OSError, ValueError, TypeError) as exc:
        print(json.dumps({"error": {"code": "invalid_input", "message": str(exc)}}, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 2 if args.command == "batch-update" and result["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
