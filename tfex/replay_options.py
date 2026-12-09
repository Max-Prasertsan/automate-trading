"""Parse and validate replay options exposed by the CLI and dashboard."""

from datetime import time
from decimal import Decimal, InvalidOperation

from tfex.data import TICK
from tfex.replay import Settings


def parse_nonnegative(text: str) -> Decimal:
    try:
        value = Decimal(text)
    except InvalidOperation as error:
        raise ValueError("expected a nonnegative finite decimal") from error
    if not value.is_finite() or value < 0:
        raise ValueError("expected a nonnegative finite decimal")
    return value


def parse_exit_time(text: str) -> time:
    try:
        parsed = time.fromisoformat(text)
        if parsed.isoformat(timespec="minutes") != text:
            raise ValueError
        return Settings(exit_time=parsed).exit_time
    except ValueError as error:
        raise ValueError("exit time must be HH:MM from 16:26 through 16:54 Bangkok time") from error


def replay_settings(fee: Decimal, friction: Decimal, capital: Decimal, exit_time: time) -> Settings:
    if capital <= 0:
        raise ValueError("--capital must be positive")
    if friction % (2 * TICK):
        raise ValueError("--friction must use whole ticks per side (0.2-point round-trip increments)")
    return Settings(fee=fee, capital=capital, friction_points=friction, exit_time=exit_time)
