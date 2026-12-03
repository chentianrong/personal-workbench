"""User-local discovery and bounded startup for ProCat workspaces."""

import json
import os
import subprocess
import sys
import time
import webbrowser
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import portalocker
from platformdirs import user_data_path, user_state_path

from . import Workbench, WorkbenchError
from .agent_http import HttpClient, ProCatError
from .storage import Storage, resolve_directory


DEFAULT_PORT = 8765
DEFAULT_URL = f"http://127.0.0.1:{DEFAULT_PORT}"
START_TIMEOUT = 15
STOP_TIMEOUT = 25


def registry():
    override = os.environ.get("PROCAT_STATE_DIR")
    return Path(override).expanduser().resolve() if override else user_state_path("procat", appauthor=False)


def read_state(path):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def state_path(workspace_id):
    return registry() / f"{workspace_id}.json"


def remember(workspace_id, directory, **fields):
    path = state_path(workspace_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{uuid4()}.tmp")
    try:
        temporary.write_text(json.dumps({"data_dir": str(directory), **fields}), encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def remember_server(wb, url):
    try:
        remember(wb.id, wb.data_dir, url=url)
    except OSError:
        # The legacy server can still serve even if the user index is unavailable.
        pass


def probe(url, candidate=None):
    client = HttpClient(url, timeout=0.35)
    identity, _ = client.request("GET", "/workspace")
    if not isinstance(identity, dict) or not isinstance(identity.get("data_dir"), str):
        raise ProCatError("unexpected_service", "The service did not report a workspace identity.")
    path = resolve_directory(identity["data_dir"])
    if candidate is None:
        candidate = describe(path, "running")
    if candidate is None or identity.get("id") != candidate["id"] or str(path) != candidate["data_dir"]:
        raise ProCatError("workspace_mismatch", "The service belongs to a different workspace.")
    client.workspace_id = candidate["id"]
    health, _ = client.request("GET", "/health")
    settings, _ = client.request("GET", "/settings")
    if (health != {"status": "ready"} or not isinstance(settings, dict) or
            settings.get("data_dir") != str(path) or
            not {"today", "timezone", "revision"} <= settings.keys()):
        raise ProCatError("unexpected_service", "The workspace is not ready.")
    return {**candidate, **settings, "status": "ready", "url": client.url}


def describe(directory, source):
    storage = Storage(directory)
    try:
        workspace_id, state = storage.metadata()
    except FileNotFoundError:
        if storage.database.is_file():
            raise WorkbenchError("storage_corrupt", "Workspace metadata is missing.") from None
        return None
    if state != "ready":
        return None
    name = "个人工作台" if source == "default" else directory.name
    candidate = {"id": workspace_id, "name": name, "data_dir": str(directory), "source": source,
                 "status": "stopped"}
    if source == "restore":
        restored = datetime.fromtimestamp(storage.marker.stat().st_mtime, UTC)
        candidate.update(name=f"恢复副本 {restored:%Y-%m-%d %H:%M UTC}", restored_at=restored.isoformat())
    return candidate


def discovered():
    default = resolve_directory(user_data_path("personal-workbench", appauthor=False))
    paths = {default: "default"}
    paths.setdefault(resolve_directory(None), "configured")
    try:
        live = probe(DEFAULT_URL)
    except (ProCatError, WorkbenchError, OSError):
        live = None
    if live:
        paths.setdefault(Path(live["data_dir"]), "running")
    for path in sorted(registry().glob("*.json")):
        entry = read_state(path)
        if isinstance(entry.get("data_dir"), str):
            paths.setdefault(resolve_directory(entry["data_dir"]), "registered")
    for directory in tuple(paths):
        restored = directory.parent / "personal-workbench-restores"
        for path in sorted(restored.glob("*/workspace.json")):
            paths[resolve_directory(path.parent)] = "restore"
    candidates = []
    errors = []
    for path, source in paths.items():
        try:
            item = describe(path, source)
        except (WorkbenchError, OSError) as exc:
            errors.append({"data_dir": str(path), "code": getattr(exc, "code", "storage_error"),
                           "message": str(exc)})
            continue
        if item is not None:
            candidates.append(item)
    return candidates, errors, live


def runtime(candidate, live=None):
    path = state_path(candidate["id"])
    entry = read_state(path)
    if entry.get("data_dir") != candidate["data_dir"]:
        entry = {}
    if live and live["id"] == candidate["id"] and live["data_dir"] == candidate["data_dir"]:
        return {**live, **candidate, "status": "ready"}
    if isinstance(entry.get("url"), str):
        try:
            return probe(entry["url"], candidate)
        except ProCatError as exc:
            if exc.code == "workspace_mismatch":
                return {**candidate, "status": "failed", "error": exc.as_dict()}
    if isinstance(entry.get("deadline"), (int, float)):
        if time.time() < entry["deadline"]:
            return {**candidate, "status": "starting"}
        return {**candidate, "status": "failed", "error": {"code": "startup_timeout"}}
    if "error" in entry:
        return {**candidate, "status": "failed", "error": entry["error"]}
    return candidate


def select(candidates, workspace_id):
    matches = [item for item in candidates if item["id"] == workspace_id]
    if not matches:
        raise ProCatError("workspace_not_found", "No local workspace has this ID.")
    if len(matches) != 1:
        raise ProCatError("workspace_ambiguous", "More than one directory has this workspace ID.",
                          details=matches)
    return matches[0]


def ready_client(workspace_id):
    candidates, _, live = discovered()
    result = runtime(select(candidates, workspace_id), live)
    if result["status"] != "ready":
        if result.get("error", {}).get("code") == "workspace_mismatch":
            raise ProCatError("workspace_mismatch", "The service belongs to a different workspace.")
        raise ProCatError("workspace_not_ready", "Start the selected workspace first.", details=result)
    client = HttpClient(result["url"])
    client.workspace_id = workspace_id
    return client, result


def initialize():
    directory = resolve_directory(None)
    with portalocker.Lock(registry_lock("init"), mode="a", timeout=START_TIMEOUT):
        existing = describe(directory, "configured")
        wb = Workbench.open(directory) if existing is None else None
        workspace_id = wb.id if wb else existing["id"]
        if not state_path(workspace_id).is_file():
            remember(workspace_id, directory)
    candidates, _, live = discovered()
    return {**runtime(select(candidates, workspace_id), live), "created": existing is None}


def registry_lock(name):
    root = registry()
    root.mkdir(parents=True, exist_ok=True)
    return root / f"{name}.lock"


def start(candidate, *, port=DEFAULT_PORT, fallback_port=True):
    workspace_id = candidate["id"]
    with portalocker.Lock(registry_lock(workspace_id), mode="a", timeout=STOP_TIMEOUT + 5):
        return start_locked(candidate, port, fallback_port)


def start_locked(candidate, port, fallback_port):
    current = runtime(candidate)
    if current["status"] != "ready":
        try:
            current = probe(DEFAULT_URL, candidate)
        except ProCatError:
            pass
    if current["status"] == "ready":
        if not fallback_port and HttpClient(current["url"]).port != port:
            raise ProCatError("workspace_in_use", f"This workspace is already running at {current['url']}.")
        return {**current, "reused": True}

    directory = candidate["data_dir"]
    workspace_id = candidate["id"]
    if current["status"] == "starting":
        # A previous requester may have exited while its server was starting.
        deadline = read_state(state_path(workspace_id)).get("deadline", 0)
        while time.time() < deadline:
            current = runtime(candidate)
            if current["status"] != "starting":
                break
            time.sleep(0.1)
        if current["status"] == "ready":
            return {**current, "reused": True}

    launch = uuid4().hex
    deadline = time.time() + START_TIMEOUT
    remember(workspace_id, directory, launch=launch, deadline=deadline)
    executable = Path(sys.executable)
    if os.name == "nt":
        windowless = executable.with_name("pythonw.exe")
        if windowless.is_file():
            executable = windowless
    argv = [str(executable), "-m", "personal_workbench.lifecycle", workspace_id, directory,
            launch, str(port), "1" if fallback_port else "0"]
    process = None
    error = None
    try:
        if os.name == "nt":
            options = {"creationflags": subprocess.CREATE_NO_WINDOW}
        else:
            options = {"start_new_session": True}
        process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, **options)
        while time.time() < deadline and process.poll() is None:
            current = runtime(candidate)
            if current["status"] == "ready":
                remember(workspace_id, directory, url=current["url"], pid=process.pid)
                return {**current, "reused": False}
            if current["status"] == "failed":
                break
            time.sleep(0.1)
        error = read_state(state_path(workspace_id)).get("error")
        if not error:
            error = {"code": "startup_timeout" if time.time() >= deadline else "startup_failed"}
    except OSError as exc:
        error = {"code": "startup_failed", "message": str(exc)}
    finally:
        if error and process is not None and process.poll() is None:
            process.kill()
            process.wait(timeout=5)
    remember(workspace_id, directory, error=error)
    raise ProCatError(error["code"], error.get("message", "The workspace could not start."),
                      details={**candidate, "status": "failed"})


def serve_detached(workspace_id, directory, launch, port, fallback_port):
    from .cli import serve

    def publish(wb, url):
        entry = read_state(state_path(workspace_id))
        if entry.get("launch") != launch or time.time() >= entry["deadline"]:
            raise ProCatError("startup_timeout", "The startup request expired.")
        remember(workspace_id, directory, url=url, launch=launch, deadline=entry["deadline"], pid=os.getpid())

    try:
        storage = Storage(resolve_directory(directory))
        if storage.metadata() != (workspace_id, "ready"):
            raise ProCatError("workspace_mismatch", "The selected workspace identity changed.")
        serve(SimpleNamespace(data_dir=directory, port=int(port), no_open=True, fallback_port=fallback_port == "1"),
              managed=True, expected_id=workspace_id, on_start=publish)
    except (ProCatError, WorkbenchError, OSError, portalocker.exceptions.LockException) as exc:
        entry = read_state(state_path(workspace_id))
        if entry.get("launch") == launch:
            remember(workspace_id, directory, error={"code": getattr(exc, "code", "startup_failed"),
                                                      "message": str(exc)})
        return 1
    return 0


def stop(candidate, live=None):
    workspace_id = candidate["id"]
    with portalocker.Lock(registry_lock(workspace_id), mode="a", timeout=STOP_TIMEOUT + 5):
        current = runtime(candidate, live)
        server_lock = portalocker.Lock(Path(candidate["data_dir"]) / "procat-server.lock", mode="a",
                                      timeout=STOP_TIMEOUT, check_interval=0.1)
        if current["status"] == "ready":
            client = HttpClient(current["url"])
            client.workspace_id = workspace_id
            try:
                client.request("POST", "/workspace/stop")
            except ProCatError as exc:
                if exc.code == "not_found":
                    raise ProCatError("stop_unsupported", "This running version does not support safe stop.") from exc
                if exc.code not in ("result_unknown", "service_unavailable"):
                    raise
        elif current["status"] == "starting":
            raise ProCatError("workspace_starting", "Wait until the workspace has started before stopping it.")
        elif current.get("error", {}).get("code") == "workspace_mismatch":
            raise ProCatError("workspace_mismatch", "The service belongs to a different workspace.")

        try:
            with server_lock:
                if runtime(candidate)["status"] == "ready":
                    raise ProCatError("stop_unconfirmed", "The workspace is still responding.")
                remember(workspace_id, candidate["data_dir"])
        except portalocker.exceptions.LockException as exc:
            raise ProCatError("stop_timeout", "The workspace has not finished shutting down.") from exc
        return {**candidate, "already_stopped": current["status"] != "ready"}


def run(args):
    if args.action == "init":
        return initialize()
    candidates, errors, live = discovered()
    if args.workspace:
        candidate = select(candidates, args.workspace)
        if args.action == "stop":
            return stop(candidate, live)
        if args.action == "start":
            result = start(candidate)
            if args.open:
                webbrowser.open(result["url"])
            return result
        return runtime(candidate, live)
    items = [runtime(candidate, live) for candidate in candidates]
    if args.action == "status" and len(items) == 1:
        return items[0]
    status = "none" if not items else "multiple" if len(items) > 1 else items[0]["status"]
    return {"status": status, "items": items, "errors": errors}


if __name__ == "__main__":
    sys.exit(serve_detached(*sys.argv[1:]))
