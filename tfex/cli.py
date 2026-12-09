"""Run the credential-free SET50 futures candle screen."""

import argparse
import sys
from datetime import date
from decimal import InvalidOperation
from pathlib import Path

from tfex.jobs import job, workspace
from tfex.replay import Settings
from tfex.replay_options import parse_exit_time, parse_nonnegative, replay_settings
from tfex.set_ticker import convert
from tfex.workflows import run_backtest, run_demo


def argument_type(parse):
    """Surface input validation messages in argparse errors."""
    def parse_argument(text):
        try:
            return parse(text)
        except ValueError as error:
            raise argparse.ArgumentTypeError(str(error)) from error

    return parse_argument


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
    decimal_argument = argument_type(parse_nonnegative)
    for command in (demo, backtest):
        command.add_argument("--output", type=Path, required=True)
        command.add_argument("--fee", type=decimal_argument, default=Settings.fee, help="round-trip fees in THB")
        command.add_argument("--friction", type=decimal_argument, default=Settings.friction_points,
                             help="round-trip execution friction in S50 points")
        command.add_argument("--capital", type=decimal_argument, default=Settings.capital,
                             help="risk reference capital in THB")
        command.add_argument("--exit-time", type=argument_type(parse_exit_time), default=Settings.exit_time,
                             help="scheduled exit in Bangkok time (HH:MM from 16:26 to 16:54, default 16:50)")
    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()
    if args.command == "dashboard":
        from tfex.dashboard import serve

        return serve(args.port)
    if args.command != "import-set":
        try:
            settings = replay_settings(args.fee, args.friction, args.capital, args.exit_time)
        except ValueError as error:
            parser.error(str(error))
    try:
        with job(workspace(), args.command, args.output):
            if args.command == "import-set":
                convert(args.files, args.calendar, args.output)
                print(f"Dataset written to {args.output}")
            else:
                if args.command == "demo":
                    run_demo(args.output, settings)
                else:
                    run_backtest(args.input, args.output, args.start, args.end, args.holdout_start, settings)
                print(f"Report written to {args.output}")
    except (ValueError, OSError, InvalidOperation) as error:
        action = "Import" if args.command == "import-set" else "Replay"
        print(f"{action} failed. {error}", file=sys.stderr)
        return 1
    return 0
