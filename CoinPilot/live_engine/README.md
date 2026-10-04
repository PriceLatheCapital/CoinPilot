# Live engine

`python -m live_engine.run` (or `run_live.bat`). Runs 24/7; a "day" starts at `trading_day_reset_utc`.

## A minute
After 1m bar M closes (+`candle_close_delay_seconds`), the existing candle pipeline is polled, then for each new
closed bar: append to context → `StrategyRunner.step` (exit checks + armed entry on M, then the 15m `on_bar` when
M closes a 15m bar) — the same calls the backtest makes. Every second: dashboard commands; every 5 s: status
snapshot (heartbeat, positions with unrealised PnL, margin, liquidation estimate, manual exchange positions).

## Modes (`live_config.json` → strategies.<id>.execution)
| mode | orders | store account |
|---|---|---|
| signal | none, simulated fill (live price for entries, the level for stop/target) | `signals` |
| paper | Delta **testnet**, market entry with bracket stop/target | `master_paper` |
| live | Delta **production**, same | `master` |
Paper/live need keys for that environment in `master_credentials.json` → `broker_options`.

## Known live differences
- Signal mode exits at the stop/target level (like the backtest). Paper/live exit wherever Delta's bracket fills;
  the engine records the exchange's fill price.
- A bar older than `max_signal_age_minutes` when it arrives (engine was behind) is processed with orders suppressed,
  so a late signal never becomes a late market order.

## Restart
On start: refetch history → replay it with orders suppressed (strategy state = backtest state) → restore open positions
from `live.db` → compare with Delta's positions (paper/live). Mismatches are logged + alerted, never auto-fixed.

## Tests (from this package folder)
```
python -m pytest -q live_engine/tests
python -m live_engine.tests.parity_vs_backtest 2026-09-01 2026-09-07   # your stored history
python -m live_engine.run --replay 2026-09-25
```
