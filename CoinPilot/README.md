# CoinPilot package

Run everything from this folder (`CoinPilot\CoinPilot`).

## First-time setup (on your PC)

```powershell
cd C:\Users\bhand\Downloads\Private\Crypto\CoinPilot
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
cd CoinPilot
python -m tools.migrate_env        # copies keys/Telegram/strategy values from your old .env
```
Then open `config_files\accounts\master_risk_config.json` and set `account_balance` (USD).
Optional: copy `..\..\Delta_Trading_Bot\data\market\BTCUSD_1m.parquet` to `live_data\market\` to skip the
60-day download.

## Daily use

| | |
|---|---|
| `run_check.bat` | read-only: market data, which Delta environment (TESTNET/PRODUCTION), balance, positions |
| `run_live.bat` | the engine, 24/7. Stop with Ctrl+C. Restarting is safe (state is rebuilt) |
| `run_dashboard.bat` | dashboard at http://127.0.0.1:8765 (`stop_dashboard.bat` frees the port) |
| `run_tests.bat` | all tests (parity, risk, session) |

`config_files\live_config.json` → `strategies.ema_segment.execution`:
`signal` (Telegram only) → `paper` (real orders on Delta **testnet**) → `live` (production).
A change applies to the next entry; an open position always exits the way it entered.

## Layout

| folder | what |
|---|---|
| `shared/data_fetcher` | the old bot's Delta candle code, unchanged + `history_loader` |
| `shared/runner` | `StrategyRunner` (the one loop backtest and live share) + `backtest.run_backtest` |
| `shared/risk_core`, `shared/order_core` | sizing, limits, ledger, OrderManager (TradePilot design, crypto: long/short, margin, leverage) |
| `strategies/ema_segment` | the live strategy, ported bar-by-bar; `exit_rules.md` in plain English |
| `strategy_manager` | per-symbol context: closed 1m bars → closed 5m/15m bars + EMAs |
| `brokers/delta`, `brokers/backtester` | real Delta orders (testnet/prod) and the simulated broker |
| `client_manager` | accounts, credentials/risk loaders, runtime wiring (master + clients) |
| `live_engine` | engine, store (`live_data/live.db`), Telegram, check, replay, tests |
| `dashboard` | FastAPI + vanilla-JS UI: Live, Results, Risk & Allocation (see below) |
| `dev_strategies`, `analysis` | notebooks and one-off studies (use `shared.runner.backtest`) |

## Backtest in a notebook

**`analysis/ema_segment_backtest.ipynb`** is the full study: settings/override cell → data (seeded once from the
`Crypto DataBase` Delta 1m file, topped up from Delta) → `run_backtest(..., save=True)` → trades, headline stats,
exit-reason split (stop / partial + stop at cost / target), equity + drawdown, PnL by month / weekday / year, entry-time
features (`analysis/ema_segment_features.py`) and variable importance (`shared/trade_manager/trade_evaluation.py`).
Open it in VS Code / Jupyter with the `venv` interpreter and *Run All* (about 5 minutes on the full history).


```python
from shared.data_fetcher.history_loader import load_one_minute
from shared.runner.backtest import run_backtest
res = run_backtest(["ema_segment"], {"BTCUSD": load_one_minute("BTCUSD")})
res["trades"]

run_backtest(["ema_segment"], {"BTCUSD": load_one_minute("BTCUSD")}, save=True, label="60d")   # -> dashboard Backtest views
```
`save=True` writes `strategies_data/backtests/<account>/<strategy>/<YYYYMMDD_YYYYMMDD>.parquet` (one row per fill, same
shape as live.db) plus a `.json` with the capital figures and settings used. The dashboard shows the newest run per
account + strategy; saving the same period again replaces it.

Same strategy class, sizing and exit checks as live. `python -m live_engine.tests.parity_vs_backtest 2026-09-01 2026-09-07`
replays those days through the live engine on your real data and checks the trades match.

## Dashboard

`run_dashboard.bat` (or `python -m uvicorn dashboard.app.main:app --port 8765` from this folder). API docs at `/api/docs`.
Same look and code patterns as TradePilot's dashboard (dark theme, left sidebar, vanilla JS, hand-built SVG charts, no
build step), adapted to Delta / BTCUSD / USD / points. The **Backtest / Live** toggle (top right) switches every data page
between saved backtest runs and `live_data/live.db` (books: Signals, Paper · testnet, Master · live).
It never talks to Delta and never returns secrets: it reads live.db (the engine's 5-second snapshot), the risk configs,
`live_config.json`, the saved runs, and the credentials files only to list which environments have keys.

| page | what |
|---|---|
| Overview | accounts / strategies / data window / saved runs; one growth card per account (click → Results); latest trades; saved runs |
| Results | account, strategy and range chips (1M…All, Custom); growth chart (Growth % / Equity $, on capital / on allocated); net PnL, returns, win rate, profit factor, avg win/loss (+ points), drawdown, fees & funding; PnL calendar (Mon–Sun), daily, monthly, weekday, by strategy; trades table |
| Accounts | all accounts' growth side by side (click the legend to hide one); accounts × strategies table |
| Risk & Allocation | starting capital, shared/fixed allocation, account limits, per-strategy risk/leverage; draft → review → atomic save with `.bak` + audit log; re-pin (shared mode re-pins the pool) |
| Live Control | engine card (running, mode badge, last bar, feed, sizing capital, errors, Pause all / Close everything); per strategy: Real orders switch (type `LIVE`), Paper-on-testnet switch, open / armed / entries today / realised, pause, close; book cards with Delta wallet; open positions with Close; **manual Delta positions** (read-only); fills today; engine events; commands |

Commands are refused (409) when the engine heartbeat is older than 30 s. Enable/disable and risk changes apply on the
next engine start; execution mode applies to the next entry. Test/sandbox env vars: `COINPILOT_RISK_SANDBOX`,
`COINPILOT_LIVE_DB`, `COINPILOT_LIVE_CONFIG`, `COINPILOT_LIVE_CAPITAL_STATE`, `COINPILOT_BACKTESTS_DIR`.
