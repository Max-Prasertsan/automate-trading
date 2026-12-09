# TFEX Quant Engine

The first milestone is a credential-free candle replay for one-contract late-session S50 momentum. The [implementation plan](docs/implementation-plan.md) covers the subsequent data and execution validation.

## Run the synthetic demo

```powershell
python -m tfex demo --output artifacts/demo
python -m unittest discover -s tests
```

Python 3.11 or newer is sufficient. The replay uses the standard library. To
install the toolkit and use the `tfex` command, run `python -m pip install .`
in your environment.

```powershell
docker build -t tfex-replay .
docker create --name tfex-demo tfex-replay
docker start -a tfex-demo
docker cp tfex-demo:/artifacts/demo ./artifacts/
docker rm tfex-demo
```

Create `artifacts` first if it does not exist. Reports contain trades, realized equity, session diagnostics, metrics, and a Markdown summary. Each run needs a fresh output directory.

## Project layout

| Path | Responsibility |
|---|---|
| `tfex/cli.py`, `tfex/dashboard.py` | Command-line and local HTTP entry points. |
| `tfex/replay_options.py`, `tfex/workflows.py` | Shared input validation and replay workflows. |
| `tfex/replay.py` | Strategy screening, fill assumptions, and trade outcomes. |
| `tfex/data.py`, `tfex/set_ticker.py` | Dataset schemas, CSV input, synthetic fixtures, and SET ticker conversion. |
| `tfex/reporting.py`, `tfex/jobs.py` | Report generation and shared workspace job tracking. |
| `tests/`, `scripts/`, `docs/` | Automated tests, the optional Settrade probe, and research documentation. |

## Check Yuanta Settrade access

Fill in the local `.env` using the fields in [`.env.example`](.env.example), install the optional dependencies with `python -m pip install -r requirements-settrade.txt`, and run `python scripts/probe_settrade.py --check-connection`. See the [Settrade setup and coverage guide](docs/settrade-coverage.md) for credential setup and the read-only S50 candle probe.

## Monitor replays locally

Run `python -m tfex dashboard` from the project directory and open
[127.0.0.1:8765](http://127.0.0.1:8765). Use `--port` to pick a different port.
Choose **Synthetic demo** to generate a report or **Imported candles** to screen
an existing dataset with an explicit date range and holdout cutoff.
Use **Scheduled exit (Bangkok)** to compare different holding periods.

The dashboard shows the latest job state, strategy results, and downloads for
reports stored directly under `artifacts/`. CLI commands share the same job lock
when started from the project directory. Set `TFEX_ARTIFACTS` to the same absolute
directory for both entry points to share a different workspace. To list a CLI
replay in the dashboard, put its `--output` directory directly under that workspace.

The dashboard uses React and Chart.js. The Python package includes the compiled
JavaScript and CSS, so running the dashboard only requires Python. After changing
the source in `frontend/`, run `npm ci --prefix frontend` and
`npm run build --prefix frontend` to regenerate the bundled assets.

## Screen imported data

For the official SET SMART Marketplace **TFEX Trading Ticker** product (2.1), use the importer with the ITCH JSON-lines files. Unpack the public sample bundle to get the daily files. If the archive name has a descriptive suffix, extract its inner `tfex-trade_YYYYMMDD.txt` file. Daily ZIPs named `tfex-trade_YYYYMMDD.zip` also work directly.

```powershell
$tickerFiles = (Get-ChildItem ./data/raw -Filter 'tfex-trade_*.txt').FullName
python -m tfex import-set --calendar data/calendar.csv --output data/setticker $tickerFiles
```

Supply the calendar using the schema below, covering the preceding regular session, all days in the research span, and the last trading days of contracts seen in the files. The importer takes listing dates from SET's instrument directory, converts outright quarterly S50 automatic matches into 16:24–16:54 Bangkok minute bars, and writes UTC bar-open timestamps. It excludes auction, reported, and combination-to-combination trades, removes canceled trades, and leaves no-trade minutes missing. Inspect `coverage.csv` and `import.json` before interpreting a replay. The importer supports the documented ITCH format and the existing replay reads the resulting directory using `--input data/setticker`.

[SET product page and file specification](https://www.set.or.th/app/online-data/tick-data?lang=en) · [TFEX contract calendar](https://www.tfex.co.th/en/products/equity/set50-index-futures/trading-calendar)

Prepare these three CSVs in a directory such as `data`.

| File | Header | Required data |
|---|---|---|
| `calendar.csv` | `date,session` | List actual exchange trading dates as YYYY-MM-DD, with session type `regular` or `shortened`. Include the prior regular session and cover every listed expiry. Omit holidays. |
| `contracts.csv` | `symbol,listed,last_trading_day` | Include the quarterly S50 contracts available to trade on each historical date, with their listing and last trading dates. |
| `candles.csv` | `symbol,timestamp,open,high,low,close,volume` | Use one-minute bar-open timestamps with a UTC offset, tick-aligned prices, and integer contract volume. Include the prior session's final candle and each 16:24–16:54 candle for the selected contract. Include candles for the incoming contract before a roll so its prior close is available. |

```powershell
python -m tfex backtest --input data --start 2025-01-03 --end 2025-03-27 --holdout-start 2025-03-03 --output artifacts/screen
```

The date range is inclusive. For imported data, select the first date of the final 30% of regular calendar dates as `--holdout-start` and record it before examining performance. Reuse that same date across reruns. The screen scores only dates before the cutoff, including when the end date is extended. Demo prices and dates are synthetic, and the demo calculates its own 70/30 split.

The one-minute screen enters at the 16:25 open and defaults to exiting at the **16:50 open** Bangkok time, for a maximum modeled hold of 25 minutes. Use `--exit-time 16:53` with `demo` or `backtest` to change it. Valid choices are whole minutes from 16:26 through 16:54. The previous session's 16:54 bar remains the signal reference. Each report records the cutoff.

The screen applies adverse execution friction of 0.1 points per side by default and a 3.5-point stop from the modeled entry. A gap through the stop fills at the observed open before exit friction. Intrabar stop touches are modeled at the stop before exit friction. A missing or zero-volume bar after entry and before a modeled exit leaves the path unresolved. Reported P&L and equity cover closed trades, so a run with unresolved paths is incomplete. The 1.5× stress column applies higher costs to the same modeled trades. Bid/ask filters and actual fill reliability need quote replay.
