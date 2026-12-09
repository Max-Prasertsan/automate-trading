"""Serve the SET50 research dashboard on the local machine."""

import json
from datetime import date
from decimal import InvalidOperation
from functools import partial
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from queue import SimpleQueue
from threading import Thread
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from tfex.data import FILES
from tfex.jobs import JobBusy, job, status, workspace
from tfex.replay import Settings
from tfex.replay_options import parse_exit_time, parse_nonnegative, replay_settings
from tfex.reporting import REPORT_FILES
from tfex.workflows import run_backtest, run_demo


DASHBOARD_ASSETS = {
    "/assets/dashboard.js": ("dashboard.js", "text/javascript; charset=utf-8"),
    "/assets/dashboard.css": ("dashboard.css", "text/css; charset=utf-8"),
    "/assets/dashboard.js.LEGAL.txt": ("dashboard.js.LEGAL.txt", "text/plain; charset=utf-8"),
}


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


def replay_action(root, payload):
    command = payload["preset"]
    if command not in ("demo", "backtest"):
        raise ValueError("Choose a replay preset.")
    output = root / f"{command}-{uuid4().hex[:12]}"
    settings = replay_settings(
        fee=parse_nonnegative(payload["fee"]),
        friction=parse_nonnegative(payload["friction"]),
        capital=parse_nonnegative(payload["capital"]),
        exit_time=parse_exit_time(payload.get("exit_time", Settings.exit_time.isoformat(timespec="minutes"))),
    )
    if command == "demo":
        action = partial(run_demo, output, settings)
    else:
        if not payload["input"].strip():
            raise ValueError("Enter the dataset directory.")
        action = partial(
            run_imported_replay,
            Path(payload["input"].strip()).expanduser(),
            output,
            date.fromisoformat(payload["start"]),
            date.fromisoformat(payload["end"]),
            date.fromisoformat(payload["holdout"]),
            settings,
        )
    return command, output, action


def run_imported_replay(source, output, start, end, holdout, settings):
    try:
        run_backtest(source, output, start, end, holdout, settings)
    except OSError as error:
        if error.filename is None:
            raise
        path = Path(error.filename)
        if path.parent != source or path.name not in FILES:
            raise
        raise ValueError(
            f"Could not read {path.name}. Check the dataset directory and file permissions, then run the replay again."
        ) from error


def launch(root, command, output, action):
    started = SimpleQueue()

    def run():
        try:
            with job(root, command, output):
                started.put(None)
                action()
                print(f"Report written to {output}")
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
            html = files("tfex").joinpath("dashboard.html").read_bytes()
            return self.respond(HTTPStatus.OK, html, "text/html; charset=utf-8")
        if url.path in DASHBOARD_ASSETS:
            filename, content_type = DASHBOARD_ASSETS[url.path]
            asset = files("tfex").joinpath("dashboard-assets", filename).read_bytes()
            return self.respond(HTTPStatus.OK, asset, content_type)
        if url.path == "/api/status":
            return self.json(status(self.root))
        if url.path == "/api/reports":
            return self.json(reports(self.root))
        if url.path == "/api/defaults":
            return self.json({"fee": str(Settings.fee), "friction": str(Settings.friction_points),
                              "capital": str(Settings.capital),
                              "exit_time": Settings.exit_time.isoformat(timespec="minutes")})
        if url.path.startswith("/reports/"):
            filename = url.path.removeprefix("/reports/")
            name = parse_qs(url.query).get("run", [""])[0]
            if filename in REPORT_FILES:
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
            command, output, action = replay_action(self.root, payload)
            launch(self.root, command, output, action)
        except JobBusy as error:
            return self.json({"error": str(error)}, HTTPStatus.CONFLICT)
        except (KeyError, ValueError, InvalidOperation, OSError) as error:
            return self.json({"error": str(error)}, HTTPStatus.BAD_REQUEST)
        except Exception as error:
            return self.json({"error": str(error)}, HTTPStatus.INTERNAL_SERVER_ERROR)
        self.json({"name": output.name}, HTTPStatus.ACCEPTED)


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
