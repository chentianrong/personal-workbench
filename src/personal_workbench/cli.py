import argparse
import asyncio
import logging
import socket
import sys
import webbrowser
from threading import Timer

import portalocker

from . import Workbench, WorkbenchError
from .agent_http import ProCatError


def port_number(value):
    try:
        port = int(value)
        if 1 <= port <= 65535:
            return port
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("port must be an integer from 1 to 65535")


def serve(args, *, managed=False, expected_id=None, on_start=None):
    import uvicorn
    from .api import create_app

    host = "127.0.0.1"
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            listener.bind((host, args.port))
        except OSError as exc:
            if managed and getattr(args, "fallback_port", True):
                listener.bind((host, 0))
            else:
                with socket.socket() as alternative:
                    alternative.bind((host, 0))
                    port = alternative.getsockname()[1]
                raise WorkbenchError("port_unavailable", f"Port {args.port} is unavailable. "
                                     f"Try: personal-workbench serve --port {port}.") from exc
        listener.listen()
        port = listener.getsockname()[1]
        logging.basicConfig(level=logging.INFO, format="%(message)s")
        url = f"http://{host}:{port}"
        wb = Workbench.open(args.data_dir)
        if expected_id is not None and wb.id != expected_id:
            raise WorkbenchError("workspace_mismatch", "The workspace identity changed.")

        async def run():
            async def request_shutdown():
                server.should_exit = True

            server = uvicorn.Server(uvicorn.Config(
                create_app(wb, port=port, shutdown=request_shutdown),
                host=host, port=port, access_log=False, proxy_headers=False,
            ))
            worker = asyncio.create_task(server.serve(sockets=[listener]))
            try:
                while not server.started and not worker.done():
                    await asyncio.sleep(0.01)
                if server.started:
                    if not managed:
                        from .lifecycle import remember_server
                        remember_server(wb, url)
                        print(url, flush=True)
                    if not args.no_open:
                        opener = Timer(0, webbrowser.open, (url,))
                        opener.daemon = True
                        opener.start()
                await worker
            finally:
                if not worker.done():
                    worker.cancel()

        try:
            with portalocker.Lock(wb.data_dir / "procat-server.lock", mode="a", timeout=0, fail_when_locked=True):
                if on_start is not None:
                    on_start(wb, url)
                asyncio.run(run())
        except portalocker.exceptions.LockException as exc:
            raise WorkbenchError("workspace_in_use", "This workspace already has a server.") from exc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="personal-workbench", description="ProCat local workbench")
    commands = parser.add_subparsers(dest="command", required=True)
    status = commands.add_parser("status", help="Show workspace settings")
    status.add_argument("--data-dir")
    server = commands.add_parser("serve", help="Start ProCat")
    server.add_argument("--data-dir")
    server.add_argument("--port", type=port_number, default=8765)
    server.add_argument("--no-open", action="store_true")
    server.add_argument("--foreground", action="store_true", help="Run in the current terminal for diagnostics")
    backup = commands.add_parser("backup", help="Create a ZIP backup")
    backup.add_argument("archive")
    backup.add_argument("--data-dir")
    restore = commands.add_parser("restore", help="Restore into a new workspace")
    restore.add_argument("archive")
    restore.add_argument("--into", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "status":
            print(Workbench.open(args.data_dir).settings.get().model_dump_json(indent=2))
        elif args.command == "serve":
            if args.foreground:
                serve(args)
            else:
                from .lifecycle import describe, start
                wb = Workbench.open(args.data_dir)
                candidate = describe(wb.data_dir, "registered")
                result = start(candidate, port=args.port, fallback_port=False)
                print(result["url"], flush=True)
                if not args.no_open:
                    webbrowser.open(result["url"])
        elif args.command == "backup":
            print(Workbench.open(args.data_dir).backup(args.archive))
        elif args.command == "restore":
            print(Workbench.restore(args.archive, into=args.into))
    except KeyboardInterrupt:
        return 0
    except (WorkbenchError, ProCatError, OSError, portalocker.exceptions.LockException) as exc:
        print(f"{getattr(exc, 'code', 'storage_error')}: {exc}", file=sys.stderr)
        return 1
    return 0
