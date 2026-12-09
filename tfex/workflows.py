"""Run a complete replay from a dataset through report publication."""

import hashlib
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from tfex.data import FILES, load, write_demo
from tfex.replay import Settings, replay
from tfex.reporting import write_report


def _fingerprint(source: Path) -> dict[str, str]:
    digests = {}
    for name in FILES:
        with (source / name).open("rb") as stream:
            digests[name] = hashlib.file_digest(stream, "sha256").hexdigest()
    return digests


def _run(
    source: Path,
    output: Path,
    label: str,
    start: date,
    end: date,
    settings: Settings,
    holdout_start: date | None = None,
) -> None:
    fingerprints = _fingerprint(source)
    split, trades, sessions = replay(load(source), start, end, settings, holdout_start)
    if fingerprints != _fingerprint(source):
        raise ValueError("Inputs changed during replay. Retry with stable source files.")
    write_report(output, fingerprints, label, start, end, settings, split, trades, sessions)


def run_demo(output: Path, settings: Settings) -> None:
    with TemporaryDirectory() as scratch:
        source = Path(scratch) / "synthetic"
        start, end = write_demo(source)
        _run(source, output, "synthetic", start, end, settings)


def run_backtest(
    source: Path,
    output: Path,
    start: date,
    end: date,
    holdout_start: date,
    settings: Settings,
) -> None:
    _run(source, output, "imported CSV", start, end, settings, holdout_start)
