"""Serve the SET50 research dashboard on the local machine."""

import argparse
import json
from datetime import date
from decimal import InvalidOperation
from functools import partial
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from queue import SimpleQueue
from threading import Thread
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from tfex.__main__ import execute, nonnegative, validate_replay
from tfex.jobs import JobBusy, job, status, workspace
from tfex.replay import Settings


ARTIFACTS = ("summary.md", "trades.csv", "sessions.csv", "equity.csv", "metrics.json")


def report_directory(root, name):
    path = root / name
    if (not name or name.startswith(".") or Path(name).name != name
            or path.parent != root or path.resolve().parent != root):
        raise FileNotFoundError(name)
    if not (path / "metrics.json").is_file():
        raise FileNotFoundError(name)
    return path


def reports(root):
    rows = []
    for path in root.iterdir():
        try:
            directory = report_directory(root, path.name)
            metrics = directory / "metrics.json"
            if metrics.resolve().parent != directory.resolve():
                continue
            record = json.loads(metrics.read_text(encoding="utf-8"))
            if record.get("mode") == "development_candle_screen":
                rows.append({**record, "name": path.name, "modified": metrics.stat().st_mtime})
        except (OSError, ValueError, AttributeError):
            continue
    return sorted(rows, key=lambda row: row["modified"], reverse=True)


def replay_args(root, payload):
    command = payload["preset"]
    if command not in ("demo", "backtest"):
        raise ValueError("Choose a replay preset.")
    args = SimpleNamespace(
        command=command, output=root / f"{command}-{uuid4().hex[:12]}",
        fee=nonnegative(payload["fee"]), friction=nonnegative(payload["friction"]),
        capital=nonnegative(payload["capital"]),
    )
    validate_replay(args)
    if command == "backtest":
        if not payload["input"].strip():
            raise ValueError("Enter the dataset directory.")
        args.input = Path(payload["input"]).expanduser()
        args.start = date.fromisoformat(payload["start"])
        args.end = date.fromisoformat(payload["end"])
        args.holdout_start = date.fromisoformat(payload["holdout"])
    return args


def launch(root, args):
    started = SimpleQueue()

    def run():
        try:
            with job(root, args.command, args.output):
                started.put(None)
                execute(args)
        except Exception as error:
            started.put(error)

    Thread(target=run, name="tfex-replay").start()
    error = started.get()
    if error is not None:
        raise error


class DashboardHandler(BaseHTTPRequestHandler):
    def __init__(self, *args, root, **kwargs):
        self.root = root
        super().__init__(*args, **kwargs)

    def allowed_host(self):
        port = self.server.server_port
        allowed = {f"localhost:{port}", f"127.0.0.1:{port}"}
        if port == 80:
            allowed.update(("localhost", "127.0.0.1"))
        return self.headers.get("Host") in allowed

    def respond(self, code, body, content_type, filename=None):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(body)

    def json(self, data, code=HTTPStatus.OK):
        self.respond(code, json.dumps(data).encode(), "application/json")

    def do_GET(self):
        if not self.allowed_host():
            return self.json({"error": "Use the dashboard's localhost address."}, HTTPStatus.FORBIDDEN)
        url = urlsplit(self.path)
        if url.path == "/":
            html = Path(__file__).with_name("dashboard.html").read_bytes()
            return self.respond(HTTPStatus.OK, html, "text/html; charset=utf-8")
        if url.path == "/api/status":
            return self.json(status(self.root))
        if url.path == "/api/reports":
            return self.json(reports(self.root))
        if url.path == "/api/defaults":
            return self.json({"fee": str(Settings.fee), "friction": str(Settings.friction_points),
                              "capital": str(Settings.capital)})
        if url.path.startswith("/reports/"):
            filename = url.path.removeprefix("/reports/")
            name = parse_qs(url.query).get("run", [""])[0]
            if filename in ARTIFACTS:
                try:
                    directory = report_directory(self.root, name)
                    artifact = directory / filename
                    if artifact.resolve().parent == directory.resolve():
                        return self.respond(HTTPStatus.OK, artifact.read_bytes(),
                                            "application/octet-stream", filename)
                except OSError:
                    pass
        self.json({"error": "Page or report not found."}, HTTPStatus.NOT_FOUND)

    def do_POST(self):
        host = self.headers.get("Host")
        if not self.allowed_host() or self.headers.get("Origin") != f"http://{host}":
            return self.json({"error": "Open the dashboard locally to start a replay."}, HTTPStatus.FORBIDDEN)
        if self.path != "/api/replay":
            return self.json({"error": "Page not found."}, HTTPStatus.NOT_FOUND)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 8192 or self.headers.get_content_type() != "application/json":
                raise ValueError("Expected a replay configuration.")
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict) or not all(isinstance(value, str) for value in payload.values()):
                raise ValueError("Expected replay settings as text.")
            args = replay_args(self.root, payload)
            launch(self.root, args)
        except JobBusy as error:
            return self.json({"error": str(error)}, HTTPStatus.CONFLICT)
        except (argparse.ArgumentTypeError, KeyError, ValueError, InvalidOperation, OSError) as error:
            return self.json({"error": str(error)}, HTTPStatus.BAD_REQUEST)
        except Exception as error:
            return self.json({"error": str(error)}, HTTPStatus.INTERNAL_SERVER_ERROR)
        self.json({"name": args.output.name}, HTTPStatus.ACCEPTED)


def serve(port):
    root = workspace()
    try:
        root.mkdir(parents=True, exist_ok=True)
        handler = partial(DashboardHandler, root=root)
        with ThreadingHTTPServer(("127.0.0.1", port), handler) as server:
            print(f"Dashboard at http://127.0.0.1:{server.server_port}", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        return 0
    except (OSError, OverflowError) as error:
        print(f"Dashboard failed. {error}")
        return 1
