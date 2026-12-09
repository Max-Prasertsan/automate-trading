from datetime import date, time
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from tfex.data import Candle, Contract, Dataset, WINDOW, load, write_demo
from tfex.replay import Settings, play, replay


def candle(price):
    value = Decimal(price)
    return Candle(value, value, value, value, 1)


class ReplayTest(TestCase):
    def test_long_short_and_stress_costs(self):
        for side, exit_price in ((1, "903"), (-1, "897")):
            with self.subTest(side=side):
                bars = [candle("900")] * len(WINDOW)
                bars[-1] = candle(exit_price)
                trade = play(date(2025, 1, 3), "S50H25", "momentum", side, bars, Settings(exit_time=WINDOW[-1]))
                self.assertEqual(trade["exit_reason"], "time_exit")
                self.assertEqual(trade["gross_thb"], Decimal("600.00"))
                self.assertEqual(trade["net_thb"], Decimal("392.87"))
                self.assertEqual(trade["stress_net_thb"], Decimal("289.31"))

    def test_stop_gap_and_unresolved_exit(self):
        day = date(2025, 1, 3)
        bars = [candle("900")] * len(WINDOW)
        bars[-1] = None
        self.assertIsNone(play(day, "S50H25", "momentum", 1, bars, Settings(exit_time=WINDOW[-1])))
        bars[2] = candle("895")
        trade = play(day, "S50H25", "momentum", 1, bars, Settings())
        self.assertEqual(trade["exit_reason"], "stop_at_open")
        self.assertEqual(trade["net_thb"], Decimal("-1207.13"))
        bars[2] = Candle(Decimal("900"), Decimal("901"), Decimal("896"), Decimal("900"), 1)
        trade = play(day, "S50H25", "momentum", 1, bars, Settings())
        self.assertEqual(trade["exit_reason"], "intrabar_stop_proxy")
        self.assertEqual(trade["exit_price_before_friction"], Decimal("896.6"))

    def test_exit_cutoff_does_not_change_signal_or_read_later_bars(self):
        with TemporaryDirectory() as scratch:
            root = Path(scratch) / "inputs"
            start, end = write_demo(root)
            dataset = load(root)
            # This bar would make the later exit unresolved. The previous day's
            # 16:54 bar remains the signal reference for the first session.
            del dataset.bars["S50H25", start, time(16, 54)]
            previous_day = max(day for day in dataset.calendar if day < start)
            dataset.bars["S50H25", previous_day, time(16, 50)] = candle("890")
            _, early, _ = replay(dataset, start, end, Settings())
            first = next(trade for trade in early if trade["strategy"] == "momentum")
            self.assertEqual(first["date"], start.isoformat())
            self.assertEqual(first["side"], "short")
            self.assertEqual(first["exit_time_bangkok"], "16:50")
            _, late, sessions = replay(dataset, start, end, Settings(exit_time=time(16, 54)))
            self.assertFalse(any(trade["date"] == start.isoformat() for trade in late))
            self.assertEqual(sessions[0]["momentum"], "unresolved_path_or_exit")

    def test_exit_cutoff_must_be_after_entry_and_before_close(self):
        for cutoff in (time(16, 25), time(16, 50, 30), time(16, 55)):
            with self.subTest(cutoff=cutoff), self.assertRaises(ValueError):
                Settings(exit_time=cutoff)

    def test_holdout_and_risk_skip(self):
        with TemporaryDirectory() as scratch:
            root = Path(scratch) / "inputs"
            start, end = write_demo(root)
            dataset = load(root)
            split, trades, sessions = replay(dataset, start, end, Settings())
            self.assertTrue(trades)
            self.assertTrue(all(trade["date"] < split.isoformat() for trade in trades))
            self.assertEqual(sum(row["status"] == "reserved" for row in sessions), 5)
            extended_end = max(dataset.calendar)
            extended_split, extended_trades, _ = replay(dataset, start, extended_end, Settings(), split)
            self.assertEqual(extended_split, split)
            self.assertEqual(extended_trades, trades)
            _, low_capital_trades, low_capital_sessions = replay(
                dataset, start, end, Settings(capital=Decimal("1000"))
            )
            self.assertFalse(low_capital_trades)
            self.assertIn("risk_skip", {row["momentum"] for row in low_capital_sessions})

    def test_roll_uses_the_new_contracts_prior_close(self):
        dates = [date(2025, 3, day) for day in (24, 25, 26, 27, 28)]
        june_expiry = date(2025, 6, 27)
        calendar = dict.fromkeys([*dates, june_expiry], "regular")
        contracts = [Contract("S50H25", dates[0], dates[-1]), Contract("S50M25", dates[0], june_expiry)]
        bars = {("S50H25", dates[1], time(16, 54)): candle("800")}
        bars.update({("S50M25", dates[3], stamp): candle("900") for stamp in WINDOW})
        _, _, sessions = replay(Dataset(calendar, contracts, bars), dates[2], june_expiry, Settings())
        self.assertEqual(sessions[0]["contract"], "S50H25")
        self.assertEqual(sessions[1]["contract"], "S50M25")
        self.assertEqual(sessions[1]["status"], "missing_signal_or_entry")
