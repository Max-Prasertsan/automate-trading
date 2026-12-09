"""Load the dated calendar, contract listings, and one-minute candles."""

import csv
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

BANGKOK = timezone(timedelta(hours=7))
TICK = Decimal("0.1")
WINDOW = tuple(time(16, minute) for minute in range(24, 55))
DEFAULT_EXIT_TIME = time(16, 50)
FILES = ("calendar.csv", "contracts.csv", "candles.csv")
QUARTERLY_SYMBOL = re.compile(r"S50[HMUZ]\d{2}")


@dataclass(frozen=True)
class Candle:
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int


@dataclass(frozen=True)
class Contract:
    symbol: str
    listed: date
    expires: date


@dataclass(frozen=True)
class Dataset:
    calendar: dict[date, str]
    contracts: list[Contract]
    bars: dict[tuple[str, date, time], Candle]


def rows(path: Path, columns: str):
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        required = columns.split()
        if not reader.fieldnames or set(required) - set(reader.fieldnames):
            raise ValueError(f"{path.name} requires columns {', '.join(required)}")
        for row in reader:
            try:
                yield tuple(row[key].strip() for key in required)
            except AttributeError as error:
                raise ValueError(f"{path.name} row {reader.line_num} is incomplete") from error


def load_calendar(path: Path):
    calendar = {}
    for day_text, session in rows(path, "date session"):
        day = date.fromisoformat(day_text)
        if session not in {"regular", "shortened"} or day in calendar:
            raise ValueError(f"Invalid or duplicate calendar entry for {day}")
        calendar[day] = session
    if not calendar:
        raise ValueError("Calendar must contain at least one session")
    return calendar


def load(root: Path) -> Dataset:
    calendar = load_calendar(root / FILES[0])

    contracts = {}
    for symbol, listed_text, expiry_text in rows(root / FILES[1], "symbol listed last_trading_day"):
        listed, expiry = date.fromisoformat(listed_text), date.fromisoformat(expiry_text)
        if (not QUARTERLY_SYMBOL.fullmatch(symbol) or symbol in contracts
                or listed >= expiry or expiry not in calendar):
            raise ValueError(f"Invalid or duplicate quarterly contract {symbol}")
        contracts[symbol] = Contract(symbol, listed, expiry)

    bars = {}
    for symbol, stamp, opening, high, low, close, volume in rows(
        root / FILES[2], "symbol timestamp open high low close volume"
    ):
        timestamp = datetime.fromisoformat(stamp)
        if timestamp.tzinfo is None or timestamp.second or timestamp.microsecond:
            raise ValueError(f"Expected a timezone-aware minute timestamp at {symbol} {stamp}")
        local = timestamp.astimezone(BANGKOK)
        contract = contracts.get(symbol)
        if not contract or local.date() not in calendar or not contract.listed <= local.date() <= contract.expires:
            raise ValueError(f"Candle outside the declared calendar or contract life at {symbol} {stamp}")
        try:
            prices = tuple(Decimal(value) for value in (opening, high, low, close))
            if any(not price.is_finite() or price <= 0 or price % TICK for price in prices):
                raise ValueError("Expected positive S50 tick-aligned prices")
            candle = Candle(*prices, int(volume))
        except (InvalidOperation, ValueError) as error:
            raise ValueError(f"Invalid OHLCV at {symbol} {stamp}") from error
        if candle.volume < 0 or not (
            candle.low <= min(candle.open, candle.close) <= max(candle.open, candle.close) <= candle.high
        ):
            raise ValueError(f"Invalid OHLCV at {symbol} {stamp}")
        key = (symbol, local.date(), local.time())
        if key in bars and bars[key] != candle:
            raise ValueError(f"Conflicting duplicate at {symbol} {stamp}")
        bars[key] = candle
    if not calendar or not contracts or not bars:
        raise ValueError("Calendar, contracts, and candle inputs must each contain data")
    return Dataset(calendar, list(contracts.values()), bars)


def write_csv(path, fields, records):
    with path.open("w", encoding="utf-8", newline="") as output:
        writer = csv.writer(output, lineterminator="\n")
        writer.writerow(fields)
        writer.writerows(records)


def write_demo(root: Path):
    """Build deterministic, deliberately artificial data for exercising the CLI."""
    root.mkdir(parents=True)
    first = date(2025, 1, 2)
    expiry = date(2025, 3, 28)
    days = [
        first + timedelta(days=offset)
        for offset in range((expiry - first).days + 1)
        if (first + timedelta(days=offset)).weekday() < 5
    ]
    symbol = "S50H25"
    write_csv(root / FILES[0], ("date", "session"), ((day, "regular") for day in days))
    write_csv(root / FILES[1], ("symbol", "listed", "last_trading_day"), [(symbol, first, expiry)])
    candles = []
    previous_close = 900
    holding_minutes = WINDOW[-1].minute - WINDOW[1].minute
    for index, day in enumerate(days[:15]):
        direction = (1, -1, 0)[index % 3]
        signal_price = previous_close + 2 * direction
        for minute in WINDOW:
            elapsed = max(0, minute.minute - WINDOW[1].minute)
            move = elapsed * 3 // holding_minutes
            price = signal_price + direction * move
            stamp = datetime.combine(day, minute, BANGKOK).astimezone(timezone.utc)
            candles.append((symbol, stamp.isoformat(), price, price, price, price, 10))
        previous_close = price
    write_csv(root / FILES[2], ("symbol", "timestamp", "open", "high", "low", "close", "volume"), candles)
    return days[1], days[14]
