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
| `dev_strategies`, `analysis` | notebooks and one-off studies (use `shared.runner.backtest`) |

## Backtest in a notebook

```python
from shared.data_fetcher.history_loader import load_one_minute
from shared.runner.backtest import run_backtest
res = run_backtest(["ema_segment"], {"BTCUSD": load_one_minute("BTCUSD")})
res["trades"]
```
Same strategy class, sizing and exit checks as live. `python -m live_engine.tests.parity_vs_backtest 2026-09-01 2026-09-07`
replays those days through the live engine on your real data and checks the trades match.
