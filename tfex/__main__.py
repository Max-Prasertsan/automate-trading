"""Run the credential-free SET50 futures candle screen."""

import argparse
import hashlib
import json
import sys
from dataclasses import asdict
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tempfile import TemporaryDirectory

from tfex.data import FILES, TICK, load, write_csv, write_demo
from tfex.jobs import job, workspace
from tfex.replay import STRATEGIES, Settings, money, replay
from tfex.set_ticker import convert

TRADE_FIELDS = (
    "date", "contract", "strategy", "side", "entry_open", "entry_fill_proxy", "stop",
    "exit_time_bangkok", "exit_price_before_friction", "exit_reason",
    "gross_thb", "net_thb", "stress_net_thb",
)
SESSION_FIELDS = ("date", "contract", "status", *STRATEGIES)


def fingerprint(source):
    digests = {}
    for name in FILES:
        with (source / name).open("rb") as stream:
            digests[name] = hashlib.file_digest(stream, "sha256").hexdigest()
    return digests


def report(output, fingerprints, source_label, start, end, settings, split, trades, sessions):
    by_day = {(row["strategy"], row["date"]): row for row in trades}
    equity_rows = []
    metrics = {}
    for strategy in STRATEGIES:
        equity = peak = settings.capital
        drawdown = gross = net = stress_net = count = wins = 0
        screened = unresolved = 0
        for session in sessions:
            if session["status"] != "screened":
                continue
            screened += 1
            unresolved += session[strategy] == "unresolved_path_or_exit"
            trade = by_day.get((strategy, session["date"]))
            if trade:
                gross += trade["gross_thb"]
                net += trade["net_thb"]
                stress_net += trade["stress_net_thb"]
                count += 1
                wins += trade["net_thb"] > 0
                equity = settings.capital + net
                peak = max(peak, equity)
                drawdown = max(drawdown, peak - equity)
            equity_rows.append((strategy, session["date"], money(equity), session[strategy]))
        metrics[strategy] = {
            "screened_sessions": screened, "closed_trades": count, "winning_trades": wins,
            "unresolved_sessions": unresolved, "gross_thb_closed": money(gross),
            "net_thb_closed": money(net), "stress_net_thb_closed": money(stress_net),
            "net_thb_per_closed_trade": money(net / count) if count else None,
            "max_realized_drawdown_thb_closed": money(drawdown),
        }
    record = {
        "mode": "development_candle_screen", "source": source_label, "start": start, "end": end,
        "holdout_start_inclusive": split, "reserved_sessions": sum(s["status"] == "reserved" for s in sessions),
        "inputs_sha256": fingerprints,
        "settings": asdict(settings), "metrics": metrics,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent, prefix=".tfex-") as staging:
        artifacts = Path(staging) / "report"
        artifacts.mkdir()
        write_csv(artifacts / "trades.csv", TRADE_FIELDS, (tuple(row[k] for k in TRADE_FIELDS) for row in trades))
        write_csv(artifacts / "sessions.csv", SESSION_FIELDS, (tuple(row[k] for k in SESSION_FIELDS) for row in sessions))
        write_csv(artifacts / "equity.csv", ("strategy", "date", "realized_equity_thb", "status"), equity_rows)
        (artifacts / "metrics.json").write_text(json.dumps(record, indent=2, default=str) + "\n", encoding="utf-8")
        lines = [
            "# SET50 development candle screen", "",
            f"Data source **{source_label}**", f"Holdout reserved from **{split}**",
            "", "Totals cover closed trades only. Unresolved paths make that comparison incomplete.",
            "", "| Strategy | Screened days | Closed trades | Unresolved | Net THB | Net THB at 1.5x costs |",
            "|---|---:|---:|---:|---:|---:|",
        ]
        for name, values in metrics.items():
            lines.append(
                f"| {name} | {values['screened_sessions']} | {values['closed_trades']} | "
                f"{values['unresolved_sessions']} | {values['net_thb_closed']} | {values['stress_net_thb_closed']} |"
            )
        (artifacts / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        if output.exists():
            raise ValueError("Report directory already exists. Choose a new --output path.")
        artifacts.rename(output)


def run(args, source, label, start, end, holdout_start=None):
    settings = Settings(fee=args.fee, capital=args.capital, friction_points=args.friction)
    fingerprints = fingerprint(source)
    split, trades, sessions = replay(load(source), start, end, settings, holdout_start)
    if fingerprints != fingerprint(source):
        raise ValueError("Inputs changed during replay. Retry with stable source files.")
    report(args.output, fingerprints, label, start, end, settings, split, trades, sessions)
    print(f"Report written to {args.output}")


def nonnegative(text):
    try:
        value = Decimal(text)
    except InvalidOperation as error:
        raise argparse.ArgumentTypeError("expected a nonnegative finite decimal") from error
    if not value.is_finite() or value < 0:
        raise argparse.ArgumentTypeError("expected a nonnegative finite decimal")
    return value


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("demo", help="run with deterministic synthetic data")
    backtest = commands.add_parser("backtest", help="run with imported one-minute CSV data")
    backtest.add_argument("--input", type=Path, required=True)
    backtest.add_argument("--start", type=date.fromisoformat, required=True)
    backtest.add_argument("--end", type=date.fromisoformat, required=True)
    backtest.add_argument("--holdout-start", type=date.fromisoformat, required=True)
    importer = commands.add_parser("import-set", help="convert daily SET Trading Ticker files")
    importer.add_argument("--calendar", type=Path, required=True)
    importer.add_argument("--output", type=Path, required=True)
    importer.add_argument("files", type=Path, nargs="+")
    dashboard = commands.add_parser("dashboard", help="serve the localhost replay dashboard")
    dashboard.add_argument("--port", type=int, default=8765)
    for command in (demo, backtest):
        command.add_argument("--output", type=Path, required=True)
        command.add_argument("--fee", type=nonnegative, default=Settings.fee, help="round-trip fees in THB")
        command.add_argument("--friction", type=nonnegative, default=Settings.friction_points,
                             help="round-trip execution friction in S50 points")
        command.add_argument("--capital", type=nonnegative, default=Settings.capital, help="risk reference capital in THB")
    return parser


def execute(args):
    if args.command == "import-set":
        convert(args.files, args.calendar, args.output)
        print(f"Dataset written to {args.output}")
        return
    if args.command == "demo":
        with TemporaryDirectory() as scratch:
            source = Path(scratch) / "synthetic"
            start, end = write_demo(source)
            run(args, source, "synthetic", start, end)
    else:
        run(args, args.input, "imported CSV", args.start, args.end, args.holdout_start)


def validate_replay(args):
    if args.capital <= 0:
        raise ValueError("--capital must be positive")
    if args.friction % (2 * TICK):
        raise ValueError("--friction must use whole ticks per side (0.2-point round-trip increments)")


def main():
    parser = build_parser()
    args = parser.parse_args()
    if args.command == "dashboard":
        from tfex.dashboard import serve

        return serve(args.port)
    if args.command != "import-set":
        try:
            validate_replay(args)
        except ValueError as error:
            parser.error(str(error))
    try:
        with job(workspace(), args.command, args.output):
            execute(args)
    except (ValueError, OSError, InvalidOperation) as error:
        action = "Import" if args.command == "import-set" else "Replay"
        print(f"{action} failed. {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
