# Delta candle code (from the old bot, unchanged)

`delta_history.py`, `candle_pipeline.py`, `parquet_store.py` are copied as-is from `app/`. Only imports changed.
Read this before "fixing" anything here.

- Source: `GET /v2/history/candles?resolution=1m` on `api.india.delta.exchange`, at most 2000 candles per call.
- Delta returns `time` in epoch seconds = the candle's START. Converted once to a UTC index. The 10:15 bar covers 10:15:00–10:15:59.
- Each update re-fetches from (last stored bar − 3 min) to `now − api_lag` floored to the minute, and overwrites
  overlapping rows. That end can include the minute that is still forming; it is corrected on the next update.
  `live_engine/market_data.py` therefore only hands a 1m bar to strategies when `start + 1 min <= safe_end`.
- 5m / 15m bars: `CandlePipeline._closed_resample`, start-labelled, a bucket is kept only if it has every 1m bar and has
  fully ended. Backtest and live both build them this way (never fetched from Delta), via `strategy_manager/symbol_context_manager.py`.
- Gaps: a missing minute makes its 5m/15m bucket disappear (not interpolated). The overlap window refetches recent gaps.
