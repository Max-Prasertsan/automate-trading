"""Sample S50 historical candle availability and print a JSON report."""

import argparse
import json
import logging
import os
import re
import sys
from datetime import date, datetime, time, timedelta, timezone


BANGKOK = timezone(timedelta(hours=7))
CREDENTIALS = ("APP_ID", "APP_SECRET", "APP_CODE", "BROKER_ID")
SAMPLE_OFFSETS = (0, 7, 30, 90)


def contract_symbol(value):
    symbol = value.upper()
    if not re.fullmatch(r"S50[FGHJKMNQUVXZ]\d{2}", symbol):
        raise argparse.ArgumentTypeError("use an individual S50 futures symbol, e.g. S50Z26")
    return symbol


def parse_timestamp(value):
    if isinstance(value, str) and not value.isdecimal():
        timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return timestamp.replace(tzinfo=timestamp.tzinfo or BANGKOK).astimezone(BANGKOK)
    epoch = float(value)
    if abs(epoch) >= 100_000_000_000:
        epoch /= 1000
    return datetime.fromtimestamp(epoch, BANGKOK)


def candle_times(payload):
    if isinstance(payload, dict):
        for key in ("data", "candles"):
            if key in payload:
                return candle_times(payload[key])
        for key in ("time", "timestamp", "t"):
            if isinstance(payload.get(key), list):
                return [parse_timestamp(value) for value in payload[key]]
        if payload.get("s") == "no_data":
            return []
    if isinstance(payload, list):
        return [
            parse_timestamp(next(row[key] for key in ("time", "timestamp", "t") if key in row))
            for row in payload
        ]
    raise ValueError("Unrecognized candle response shape")


def probe(market, role, symbol, day, interval):
    start = datetime.combine(day, time.min, BANGKOK)
    end = datetime.combine(day, time.max, BANGKOK)
    result = {"role": role, "symbol": symbol, "date": day.isoformat(), "interval": interval}
    try:
        payload = market.get_candlestick(
            symbol=symbol,
            interval=interval,
            start=start.replace(tzinfo=None).isoformat(timespec="seconds"),
            end=end.replace(tzinfo=None).isoformat(timespec="seconds"),
        )
    except Exception as error:
        result.update(status="request_error", error_type=type(error).__name__)
        status = getattr(error, "status_code", None)
        if isinstance(status, int):
            result["http_status"] = status
        return result
    try:
        timestamps = candle_times(payload)
    except (TypeError, ValueError, OverflowError, OSError, StopIteration):
        result.update(status="unrecognized_response", response_type=type(payload).__name__)
        return result
    times = sorted({stamp for stamp in timestamps if start <= stamp <= end})
    step = timedelta(minutes=int(interval[:-1]))
    gaps = [
        {"after": left.isoformat(), "before": right.isoformat()}
        for left, right in zip(times, times[1:])
        if right - left > step
    ]
    result.update(
        status="returned" if times else "no_bars_in_window",
        returned_rows=len(timestamps),
        unique_bars_in_window=len(times),
        out_of_window_rows=sum(not start <= stamp <= end for stamp in timestamps),
        first_in_window=times[0].isoformat() if times else None,
        last_in_window=times[-1].isoformat() if times else None,
        gaps=gaps,
    )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for role in ("active", "expired"):
        parser.add_argument(f"--{role}", required=True, type=contract_symbol)
        parser.add_argument(f"--{role}-date", required=True, type=date.fromisoformat)
    parser.add_argument("--sample-offsets", nargs="+", type=int, default=SAMPLE_OFFSETS)
    args = parser.parse_args()
    if args.active == args.expired or 0 not in args.sample_offsets or min(args.sample_offsets) < 0:
        parser.error("choose distinct symbols and nonnegative sample offsets including 0")
    if max(args.active_date, args.expired_date) >= datetime.now(BANGKOK).date():
        parser.error("select completed trading dates in Bangkok time")

    missing = [f"SETTRADE_{key}" for key in CREDENTIALS if not os.getenv(f"SETTRADE_{key}")]
    if missing:
        parser.error(f"set environment variables {', '.join(missing)}")

    # The SDK can log provider errors. Report only the exception type and HTTP status.
    logging.disable(logging.CRITICAL)
    try:
        from settrade_v2 import Investor

        investor = Investor(**{key.lower(): os.environ[f"SETTRADE_{key}"] for key in CREDENTIALS})
        market = investor.MarketData()
    except Exception as error:
        print(f"Settrade SDK setup failed ({type(error).__name__}).", file=sys.stderr)
        return 2

    results = []
    for role, symbol, anchor in (
        ("active", args.active, args.active_date),
        ("expired", args.expired, args.expired_date),
    ):
        for offset in sorted(set(args.sample_offsets)):
            day = anchor - timedelta(days=offset)
            # Preserve the exact anchor. Move older weekend samples to Friday.
            if offset and day.weekday() >= 5:
                day -= timedelta(days=day.weekday() - 4)
            for interval in ("1m", "5m"):
                results.append(probe(market, role, symbol, day, interval))

    common_intervals = [
        interval for interval in ("1m", "5m")
        if all(
            any(
                row["role"] == role and row["date"] == anchor.isoformat()
                and row["interval"] == interval and row["status"] == "returned"
                for row in results
            )
            for role, anchor in (("active", args.active_date), ("expired", args.expired_date))
        )
    ]
    print(json.dumps({
        "common_intervals_with_anchor_bars": common_intervals,
        "results": results,
    }, indent=2))
    return 0 if common_intervals else 1


if __name__ == "__main__":
    sys.exit(main())
