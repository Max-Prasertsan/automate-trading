"""Convert SET SMART Marketplace ITCH Trading Ticker files to replay CSVs."""

import io
import json
import re
from collections import defaultdict
from contextlib import contextmanager
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

from tfex.data import BANGKOK, FILES, QUARTERLY_SYMBOL, TICK, WINDOW, Contract, load_calendar, write_csv

FILE_NAME = re.compile(r"tfex-trade_(\d{8})\.(txt|zip)", re.IGNORECASE)
NANOSECONDS = 1_000_000_000


def feed_date(value):
    text = str(value)
    if len(text) != 8 or not text.isascii() or not text.isdecimal():
        raise ValueError(f"Invalid SET date {value!r}")
    return date.fromisoformat(text)


@contextmanager
def ticker_stream(path):
    if path.suffix.lower() == ".txt":
        with path.open(encoding="utf-8-sig") as stream:
            yield stream
        return
    try:
        with ZipFile(path) as archive:
            entries = [
                name for name in archive.namelist()
                if PurePosixPath(name).name.lower() == f"{path.stem.lower()}.txt"
            ]
            if len(entries) != 1:
                raise ValueError(f"{path.name} must contain one matching daily ticker text file")
            with archive.open(entries[0]) as payload, io.TextIOWrapper(payload, encoding="utf-8-sig") as stream:
                yield stream
    except BadZipFile as error:
        raise ValueError(f"Invalid ZIP file {path.name}") from error


def messages(path):
    with ticker_stream(path) as stream:
        for line_number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
                if not isinstance(record, dict) or "msgType" not in record:
                    raise ValueError("Expected a SET ITCH message")
                yield record
            except ValueError as error:
                raise ValueError(f"{path.name}:{line_number}: invalid SET ITCH message") from error


def references(path):
    books = {}
    for record in messages(path):
        if record["msgType"] != "R" or not QUARTERLY_SYMBOL.fullmatch(record.get("symbol", "")):
            continue
        if record["financialProduct"] != "FC":
            continue
        contract = Contract(
            record["symbol"], feed_date(record["firstTradingDate"]), feed_date(record["lastTradingDate"])
        )
        scale = record["decimalsInPrice"]
        if type(scale) is not int or not 0 <= scale <= 9 or contract.listed >= contract.expires:
            raise ValueError(f"Invalid SET contract metadata for {contract.symbol}")
        book = record["orderBookId"]
        reference = (contract, scale)
        if books.setdefault(book, reference) != reference:
            raise ValueError(f"Conflicting directory records for order book {book}")
    return books


def daily_candles(path, day, books):
    deals = {}
    cancellations = set()
    for record in messages(path):
        if record["msgType"] != "i" or record["orderBookId"] not in books or record["dealSource"] != 2:
            continue
        book = record["orderBookId"]
        contract, scale = books[book]
        stamp = record["dealDateTime"]
        if type(stamp) is not int or stamp <= 0:
            raise ValueError(f"Expected an epoch-nanosecond execution time in {path.name}")
        local = datetime.fromtimestamp(stamp // NANOSECONDS, BANGKOK)
        if local.date() != day or not contract.listed <= day <= contract.expires:
            raise ValueError(f"Unexpected execution date for {contract.symbol} in {path.name}")
        minute = local.replace(second=0)
        if minute.time() not in WINDOW:
            continue
        key = (book, record["dealId"])
        if record["action"] == 3:
            cancellations.add(key)
        elif record["action"] == 1:
            raw_price, quantity = record["price"], record["quantity"]
            if type(raw_price) is not int or type(quantity) is not int or quantity <= 0:
                raise ValueError(f"Invalid trade values for {contract.symbol} in {path.name}")
            price = Decimal(raw_price).scaleb(-scale)
            if price <= 0 or price % TICK:
                raise ValueError(f"Invalid trade price for {contract.symbol} in {path.name}")
            deal = (contract.symbol, minute, stamp, price, quantity)
            if deals.setdefault(key, deal) != deal:
                raise ValueError(f"Conflicting trade ID for {contract.symbol} in {path.name}")
        else:
            raise ValueError(f"Unsupported trade action in {path.name}")
    if cancellations - deals.keys():
        raise ValueError(f"Trade cancellation has no matching execution in {path.name}")

    buckets = defaultdict(list)
    for key, (symbol, minute, stamp, price, quantity) in deals.items():
        if key not in cancellations:
            buckets[symbol, minute].append((stamp, price, quantity))
    for (symbol, minute), trades in sorted(buckets.items()):
        # The sort is stable and preserves source order for equal timestamps.
        trades.sort(key=lambda trade: trade[0])
        prices = [price for _, price, _ in trades]
        yield (
            symbol, minute.astimezone(timezone.utc).isoformat(), prices[0],
            max(prices), min(prices), prices[-1], sum(quantity for _, _, quantity in trades),
        )


def convert(paths, calendar_path: Path, output: Path):
    calendar = load_calendar(calendar_path)
    files = {}
    for path in paths:
        match = FILE_NAME.fullmatch(path.name)
        if not match:
            raise ValueError(f"Expected a daily tfex-trade_YYYYMMDD.txt or .zip file: {path.name}")
        day = feed_date(match[1])
        if day not in calendar or day in files:
            raise ValueError(f"Missing calendar date or duplicate ticker file for {day}")
        files[day] = path
    if not files:
        raise ValueError("Provide at least one SET daily ticker file")
    if output.exists():
        raise ValueError("Output directory already exists. Choose a new --output path.")

    contracts = {}
    coverage = []

    def candles():
        for day, path in sorted(files.items()):
            try:
                books = references(path)
                if not books:
                    raise ValueError(f"No quarterly S50 ITCH directory records in {path.name}")
                counts = dict.fromkeys((contract.symbol for contract, _ in books.values()), 0)
                for contract, _ in books.values():
                    if contract.expires not in calendar:
                        raise ValueError(f"Include the last trading day of {contract.symbol} in the calendar")
                    if contracts.setdefault(contract.symbol, contract) != contract:
                        raise ValueError(f"Conflicting listing dates for {contract.symbol}")
                for candle in daily_candles(path, day, books):
                    counts[candle[0]] += 1
                    yield candle
                coverage.extend((day, symbol, bars, len(WINDOW) - bars) for symbol, bars in sorted(counts.items()))
            except (KeyError, TypeError, OverflowError) as error:
                raise ValueError(f"Malformed SET ITCH field in {path.name}: {error}") from error

    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent, prefix=".set-ticker-") as staging:
        dataset = Path(staging) / "dataset"
        dataset.mkdir()
        write_csv(dataset / FILES[2], ("symbol", "timestamp", "open", "high", "low", "close", "volume"), candles())
        if not any(bars for _, _, bars, _ in coverage):
            raise ValueError("SET files yielded no quarterly S50 candles in the replay window")
        write_csv(dataset / FILES[0], ("date", "session"), sorted(calendar.items()))
        write_csv(
            dataset / FILES[1], ("symbol", "listed", "last_trading_day"),
            ((c.symbol, c.listed, c.expires) for c in sorted(contracts.values(), key=lambda c: c.symbol)),
        )
        write_csv(dataset / "coverage.csv", ("date", "symbol", "bars", "minutes_without_bar"), coverage)
        (dataset / "import.json").write_text(json.dumps({
            "format": "SET SMART Marketplace ITCH Trading Ticker",
            "source_files": [p.name for _, p in sorted(files.items())],
            "dates_without_ticker_files": [
                day.isoformat() for day in sorted(calendar)
                if min(files) <= day <= max(files) and day not in files
            ],
        }, indent=2) + "\n", encoding="utf-8")
        if output.exists():
            raise ValueError("Output directory already exists. Choose a new --output path.")
        dataset.rename(output)
