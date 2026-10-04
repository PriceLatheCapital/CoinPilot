# CoinPilot

Delta Exchange crypto bot. The architecture contract is `docs/ARCHITECTURE.md` (copied from
TradePilot's structure) -- read it before changing structure, risk, sizing or order routing.

- All new code lives in the `CoinPilot/` package; run every command from that folder.
- `app/` and `python_classes/` are the OLD live bot and research code, kept only for reference
  until the new engine has run in paper mode. Do not add to them.
- One code path for backtest and live: strategies only emit order dicts; `shared/runner/strategy_runner.py`
  drives them in both. Parity tests in `CoinPilot/live_engine/tests/` must stay green.
- The Delta candle code in `CoinPilot/shared/data_fetcher/` is the old bot's, unchanged. Wrap it, don't rewrite it.
