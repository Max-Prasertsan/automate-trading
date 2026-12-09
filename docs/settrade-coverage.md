# Yuanta Settrade setup and historical coverage

## Connect to Yuanta

Generate an App ID and App Secret under **Settrade → TFEX → Manage API user** in Yuanta. In the repository root, copy `.env.example` to `.env` if the local file is missing. Fill in `SETTRADE_APP_ID`, `SETTRADE_APP_SECRET`, `SETTRADE_APP_CODE`, and `SETTRADE_BROKER_ID` using the values for your Yuanta API profile. Enter the broker ID exactly as supplied, including any leading zero. Git ignores `.env`. Process environment variables with the same names take precedence.

```powershell
python -m pip install -r requirements-settrade.txt
python scripts/probe_settrade.py --check-connection
```

The connection check signs in to Settrade and reports whether authentication succeeded. The candle probe uses the same login and requests read-only market data.

## Sample historical candles

Use two individual S50 futures symbols from the Yuanta contract list. Pick a completed trading day for the active contract and a completed day when the expired contract was still trading. Prefer ordinary trading days away from expiration and exchange holidays.

```powershell
python scripts/probe_settrade.py --active S50Z26 --active-date 2026-12-04 --expired S50U26 --expired-date 2026-09-24
```

The symbols and dates are illustrative. Update them for your run. Add `--sample-offsets 0` for just four requests, or use the default to sample each anchor date and approximately 7, 30, and 90 calendar days earlier. Older weekend samples move to Friday. Check for holidays and periods before a contract was listed before interpreting an empty sample.

The script requests one-minute and five-minute candles for each sample. Its JSON report shows returned row counts, in-window counts, out-of-window rows, first and last in-window timestamps, and timestamp gaps. Those gaps include expected breaks such as lunch. The probe assumes timezone-less input and response timestamps are Bangkok local time. Check returned timestamps against a known trading session before using them for replay. The probe samples availability and does not establish a continuous history or a retention limit.

Exit code `0` means both anchor dates returned bars at a common interval. Exit code `1` means no common interval was observed. Exit code `2` indicates an argument or SDK setup error. Inspect older windows before choosing a source for the full backtest. If Settrade cannot cover enough completed sessions, use SET's TFEX Trading Ticker product to construct a historical OHLCV backfill.

The dashboard will be single-user with one active job at a time. The coverage report informs the data-source decision before adding dashboard ingestion.

[Yuanta API setup](https://www.yuanta.co.th/page/open_api/) · [Settrade candlestick reference](https://developer.settrade.com/open-api/api-reference/reference/sdkv2/python/market-historical-data/2_getCandlestick) · [Settrade SDK release](https://pypi.org/project/settrade-v2/2.3.0/) · [SET TFEX tick data](https://www.set.or.th/app/online-data/tick-data?lang=en)
