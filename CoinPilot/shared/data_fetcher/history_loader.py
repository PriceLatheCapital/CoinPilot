"""History for backtests and live warm-up, from the SAME parquet the live
pipeline maintains (live_data/market/<SYMBOL>_1m.parquet).

update_history() runs the existing CandlePipeline (unchanged) to bring the
file up to date from Delta; load_one_minute() just reads it."""

from pathlib import Path

import pandas as pd

from config_files.project_config import MARKET_DATA_DIR
from shared.data_fetcher.candle_pipeline import CandlePipeline
from shared.data_fetcher.parquet_store import ParquetStore


def paths(symbol, data_dir=MARKET_DATA_DIR):
    d = Path(data_dir)
    return d / f"{symbol}_1m.parquet", d / f"{symbol}_5m.parquet", d / f"{symbol}_15m.parquet"


def make_pipeline(symbol, bootstrap_days=60, api_lag_seconds=2, data_dir=MARKET_DATA_DIR):
    one, five, fifteen = paths(symbol, data_dir)
    return CandlePipeline(symbol=symbol, one_minute_path=one, five_minute_path=five, fifteen_minute_path=fifteen,
                          bootstrap_days=bootstrap_days, overlap_minutes=3, api_lag_seconds=api_lag_seconds,
                          max_gap_reports=20)


def update_history(symbol, bootstrap_days=60, api_lag_seconds=2, data_dir=MARKET_DATA_DIR):
    return make_pipeline(symbol, bootstrap_days, api_lag_seconds, data_dir).update()


def load_one_minute(symbol, start=None, end=None, data_dir=MARKET_DATA_DIR):
    df = ParquetStore.load(paths(symbol, data_dir)[0])
    if start is not None:
        df = df.loc[pd.Timestamp(start, tz="UTC") if pd.Timestamp(start).tzinfo is None else pd.Timestamp(start):]
    if end is not None:
        df = df.loc[:pd.Timestamp(end, tz="UTC") if pd.Timestamp(end).tzinfo is None else pd.Timestamp(end)]
    return df


def copy_old_bot_data(old_data_dir, symbol="BTCUSD", data_dir=MARKET_DATA_DIR):
    """One-off: reuse the 1m parquet the old bot already downloaded."""
    src = Path(old_data_dir) / f"{symbol}_1m.parquet"
    df = ParquetStore.load(src)
    if df.empty:
        raise FileNotFoundError(src)
    ParquetStore.save(paths(symbol, data_dir)[0], df)
    return len(df)
