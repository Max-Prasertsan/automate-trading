# TFEX Quant Engine implementation plan

The first deliverable is a Dockerized research CLI for one SET50 Index Futures strategy. The goal is to measure out-of-sample expectancy after realistic fills before investing in the dashboard or broker integration.

## 1. Build the replay CLI

- Use Python 3.11 and one non-root Docker image. Provide a deterministic synthetic demo and a CSV import for timezone-aware one-minute OHLCV, a dated trading calendar, and listed quarterly S50 contracts. Record fingerprints of inputs, simulation assumptions, and the split date. Write trades, equity, session diagnostics, metrics, and a summary.
- Select the nearest listed quarterly contract with at least two full sessions left before expiry. Use the 16:24 bar close and the previous regular session's 16:54 bar close for that exact contract. Take the sign of the difference. Model entry at the 16:25 open, a 3.5-point stop from the modeled fill, and scheduled exit at the 16:50 open by default. Allow a per-run exit from 16:26 through 16:54 Bangkok time. Use one contract. Compare with flat and always-long over the same dates. Document how the engine treats gaps and missing exits.
- Verify synthetic long, short, stop, roll, and missing-data scenarios before using real data. Once Yuanta credentials are available, use the [Settrade probe](settrade-coverage.md) to check authentication and sample S50 candle coverage.

## 2. Screen on one-minute candles

- Convert SET Historical TFEX Trading Ticker files with the `import-set` CLI. Validate the public sample first, then check a consecutive month covering a quarterly roll before expanding. Use a calendar covering the research window, its prior session, and the listed expiry dates. Before scoring trades, record the first date of the final 30% of regular calendar dates as a fixed holdout cutoff and reuse it across reruns. Screen only dates before the cutoff and reserve the rest for quote-based evaluation. [Import instructions](../README.md#screen-imported-data)
- Start with ฿167.13 round-trip fees and ฿40 of modeled execution friction. Report actual trade count, net expectancy, drawdown, missing-data coverage, and 1.5× cost sensitivity. A candle open is a fill proxy. Candle data cannot resolve the quote filters or exact stop execution. Proceed to quote validation only if the development results warrant it.

## 3. Validate execution and decide whether to proceed

- Compare 16:50, 16:53, and 16:54 liquidation on the same development dates. Freeze the selected cutoff, contract rule, signal, 16:25:30 entry deadline, five-second quote-age limit, 0.2-point entry spread gate, and stop before opening the holdout. At the cutoff, the future execution layer allows cancellations and position-reducing orders only and begins flattening. Replay quotes with executable prices, explicit fees, and incremental slippage. Track skipped entries, late or missed exits, and unresolved positions. [SET historical TFEX data](https://www.set.or.th/app/online-data/tick-data?lang=en)
- Require positive holdout P&L at 1.5× modeled trading costs and robustness to plausible delays. Check whether a few days account for most gains. Mark a thin or unreliable sample inconclusive. Estimate monthly economics with observed trade frequency and fixed costs. [Strategy research](strategy-research.md)

## 4. Build the dashboard and paper-trade after validation

- Add a single-user localhost dashboard for presets, job monitoring, and reports. Keep one active job across CLI and dashboard. Paper trade the locked strategy for at least 60 trading days and compare fills, spread and exit reliability with the quote replay.
- Consider a live pilot separately after confirming Yuanta fees, protective-order behavior and recovery. Defer opening-range breakout, VWAP mean reversion, and machine learning until the first strategy has a recorded result.
