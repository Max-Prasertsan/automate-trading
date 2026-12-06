import csv
import json
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

from tfex.data import BANGKOK, Candle, load
from tfex.set_ticker import convert


def trade(deal_id, second, price, *, action=1, source=2, quantity=1):
    stamp = datetime(2025, 1, 3, 16, 25, second, tzinfo=BANGKOK)
    return {
        "msgType": "i", "orderBookId": 101, "dealId": deal_id,
        "dealDateTime": int(stamp.timestamp()) * 1_000_000_000 + 999_999_999,
        "messageTime": 0, "dealSource": source,
        "action": action, "price": price, "quantity": quantity,
    }


DIRECTORY = {
    "msgType": "R", "orderBookId": 101, "financialProduct": "FC", "symbol": "S50H25",
    "firstTradingDate": 20240329, "lastTradingDate": 20250328, "decimalsInPrice": 5,
}


class SetTickerTest(TestCase):
    def test_zip_conversion_preserves_execution_order_and_filters_deals(self):
        with TemporaryDirectory() as scratch:
            root = Path(scratch)
            calendar = root / "calendar.csv"
            calendar.write_text("date,session\n2025-01-03,regular\n2025-03-28,regular\n")
            path = root / "tfex-trade_20250103.zip"
            original = trade("open", 1, 90000000, quantity=2)
            messages = [
                trade("close", 59, 90020000), original, original,
                trade("cancel", 40, 90050000, action=3),
                trade("cancel", 40, 90050000), trade("block", 45, 91000000, source=3),
                DIRECTORY,
            ]
            with ZipFile(path, "w") as archive:
                archive.writestr("inner/tfex-trade_20250103.txt", "\n".join(map(json.dumps, messages)))
            out = root / "dataset"
            convert([path], calendar, out)
            dataset = load(out)
            self.assertEqual(dataset.bars, {
                ("S50H25", date(2025, 1, 3), time(16, 25)):
                    Candle(Decimal("900"), Decimal("900.2"), Decimal("900"), Decimal("900.2"), 3)
            })
            with (out / "coverage.csv").open(newline="") as stream:
                coverage = list(csv.DictReader(stream))
            self.assertEqual(coverage[0]["minutes_without_bar"], "30")

    def test_unmatched_cancellation_does_not_publish_dataset(self):
        with TemporaryDirectory() as scratch:
            root = Path(scratch)
            calendar = root / "calendar.csv"
            calendar.write_text("date,session\n2025-01-03,regular\n2025-03-28,regular\n")
            path = root / "tfex-trade_20250103.txt"
            path.write_text("\n".join(map(json.dumps, [DIRECTORY, trade("missing", 1, 90000000, action=3)])))
            out = root / "dataset"
            with self.assertRaisesRegex(ValueError, "cancellation has no matching execution"):
                convert([path], calendar, out)
            self.assertFalse(out.exists())
