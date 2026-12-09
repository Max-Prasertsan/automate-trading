"""Deterministic candle screen for the late-session strategy."""

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from datetime import date, time

from tfex.data import DEFAULT_EXIT_TIME, WINDOW, Dataset

MULTIPLIER = 200
STRESS = Decimal("1.5")
STRATEGIES = ("momentum", "always_long", "flat")


def money(amount):
    return Decimal(amount).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class Settings:
    fee: Decimal = Decimal("167.13")
    friction_points: Decimal = Decimal("0.2")
    stop_points: Decimal = Decimal("3.5")
    capital: Decimal = Decimal("200000")
    risk_fraction: Decimal = Decimal("0.005")
    exit_time: time = DEFAULT_EXIT_TIME

    def __post_init__(self):
        if self.exit_time not in WINDOW[2:]:
            raise ValueError("Choose an exit time from 16:26 through 16:54 Bangkok time.")

    @property
    def friction(self):
        return self.friction_points * MULTIPLIER

    @property
    def planned_risk(self):
        return self.stop_points * MULTIPLIER + self.friction + self.fee


def play(day, symbol, strategy, side, bars, settings):
    entry = bars[1].open
    entry_fill = entry + side * settings.friction_points / 2
    stop = entry_fill - side * settings.stop_points
    exit_index = WINDOW.index(settings.exit_time)
    for index in range(1, exit_index + 1):
        bar = bars[index]
        if bar is None or not bar.volume:
            return None
        if index > 1 and side * (bar.open - stop) <= 0:
            exit_price, reason = bar.open, "stop_at_open"
            break
        if index == exit_index:
            exit_price, reason = bar.open, "time_exit"
            break
        if side * ((bar.low if side > 0 else bar.high) - stop) <= 0:
            exit_price, reason = stop, "intrabar_stop_proxy"
            break
    gross = side * (exit_price - entry) * MULTIPLIER
    cost = settings.fee + settings.friction
    return {
        "date": day.isoformat(), "contract": symbol, "strategy": strategy,
        "side": "long" if side == 1 else "short",
        "entry_open": entry, "entry_fill_proxy": entry_fill, "stop": stop,
        "exit_time_bangkok": WINDOW[index].isoformat(timespec="minutes"),
        "exit_price_before_friction": exit_price, "exit_reason": reason,
        "gross_thb": money(gross), "net_thb": money(gross - cost),
        "stress_net_thb": money(gross - cost * STRESS),
    }


def replay(dataset: Dataset, start: date, end: date, settings: Settings, holdout_start: date | None = None):
    calendar = sorted(dataset.calendar)
    if not calendar[0] <= start <= end <= calendar[-1]:
        raise ValueError("Replay dates must be in order and within the supplied calendar")
    regular = [day for day in calendar if dataset.calendar[day] == "regular"]
    selected = [day for day in regular if start <= day <= end]
    if len(selected) < 2:
        raise ValueError("The replay range must contain at least two regular trading dates")
    split = holdout_start or selected[len(selected) * 7 // 10]
    if split not in selected[1:]:
        raise ValueError("Holdout must start on a regular trading date after the first screening date")
    positions = {day: index for index, day in enumerate(regular)}
    trades, sessions = [], []
    for day in calendar:
        if not start <= day <= end:
            continue
        row = {"date": day.isoformat(), "contract": "", **dict.fromkeys(STRATEGIES, "")}
        sessions.append(row)
        if day >= split:
            row["status"] = "reserved"
            continue
        if day not in positions:
            row["status"] = "shortened_session"
            continue
        index = positions[day]
        candidates = [
            contract for contract in dataset.contracts
            if contract.listed <= day and index + 1 < len(regular)
            and regular[index + 1] < contract.expires
        ]
        if not candidates or index == 0:
            row["status"] = "no_contract_or_prior_session"
            continue
        symbol = min(candidates, key=lambda contract: (contract.expires, contract.symbol)).symbol
        row["contract"] = symbol
        prior = dataset.bars.get((symbol, regular[index - 1], WINDOW[-1]))
        bars = [dataset.bars.get((symbol, day, stamp)) for stamp in WINDOW]
        if any(bar is None or not bar.volume for bar in (prior, bars[0], bars[1])):
            row["status"] = "missing_signal_or_entry"
            continue
        row["status"] = "screened"
        row["flat"] = "flat"
        move = bars[0].close - prior.close
        signal = int(move > 0) - int(move < 0)
        for name, side in (("momentum", signal), ("always_long", 1)):
            if not side or settings.planned_risk > settings.capital * settings.risk_fraction:
                row[name] = "flat" if not side else "risk_skip"
                continue
            trade = play(day, symbol, name, side, bars, settings)
            row[name] = "closed" if trade else "unresolved_path_or_exit"
            if trade:
                trades.append(trade)
    return split, trades, sessions
