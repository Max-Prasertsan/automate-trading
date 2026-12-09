"""Track the current job and coordinate processes sharing an artifacts directory."""

import json
import os
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from time import sleep

if os.name == "nt":
    import msvcrt
else:
    import fcntl


class JobBusy(ValueError):
    pass


def workspace():
    return Path(os.environ.get("TFEX_ARTIFACTS", "artifacts")).resolve()


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def lock(root):
    root.mkdir(parents=True, exist_ok=True)
    with (root / ".job.lock").open("a+b") as stream:
        try:
            if os.name == "nt":
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise JobBusy("A job is already running.") from error
        except OSError as error:
            if os.name != "nt" or error.errno != 13:
                raise
            raise JobBusy("A job is already running.") from error
        yield


def status(root):
    path = root / ".job.json"
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"state": "idle"}
    if record["state"] == "running":
        try:
            with lock(root):
                record = json.loads(path.read_text(encoding="utf-8"))
                if record["state"] == "running":
                    record["state"] = "interrupted"
        except JobBusy:
            pass
    return record


@contextmanager
def job(root, command, output):
    with lock(root):
        record = {"state": "running", "command": command, "output": str(output),
                  "started": now()}
        path = root / ".job.json"
        pending = root / ".job.tmp"

        def write():
            pending.write_text(json.dumps(record), encoding="utf-8")
            for attempt in range(5):
                try:
                    pending.replace(path)
                    return
                except PermissionError as error:
                    # A Windows status reader can briefly block atomic replacement.
                    if getattr(error, "winerror", None) not in (5, 32) or attempt == 4:
                        raise
                    sleep(0.01)

        write()
        try:
            yield
        except BaseException as error:
            record.update(state="failed", error=str(error) or type(error).__name__)
            raise
        else:
            record.update(state="completed")
        finally:
            record.update(finished=now())
            write()
