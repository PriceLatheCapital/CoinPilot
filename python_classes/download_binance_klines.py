"""
Downloads Binance's free public 1-minute kline history (data.binance.vision --
no API key, no rate limits) and builds a single parquet file shaped like the
other reference sources in this project (DatetimeIndex, open/high/low/close/
volume columns), ready to load as a df3-style reference for
compare_to_reference() / apply_reference_correction() in python_classes/utils.py.

Run standalone (not imported into the notebook's per-run flow -- this hits
the network and downloads ~150-250MB, so it's meant to be run once and then
just load the saved parquet afterward):

    python python_classes/download_binance_klines.py

By default downloads BTCUSDT USD-M futures (the perpetual contract, the
closest match to what you trade on Delta) from 2020-01 through the most
recent month Binance has published. Edit SYMBOL / MARKET / START_YEAR_MONTH
below, or import and call download_klines(...) directly with different args.
"""

from __future__ import annotations

import io
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests
from tqdm import tqdm

BASE_URL = "https://data.binance.vision/data"
KLINE_COLUMNS = [
    "open_time", "open", "high", "low", "close", "volume",
    "close_time", "quote_volume", "trades",
    "taker_buy_base", "taker_buy_quote", "ignore",
]


def _month_range(start_year_month: str, end_year_month: str | None = None):
    """Yields 'YYYY-MM' strings from start (inclusive) to end (inclusive, default: current month)."""
    start = pd.Period(start_year_month, freq="M")
    end = pd.Period(end_year_month, freq="M") if end_year_month else pd.Period(datetime.now(timezone.utc), freq="M")
    period = start
    while period <= end:
        yield str(period)
        period += 1


def _month_url(symbol: str, market: str, interval: str, year_month: str) -> str:
    if market == "spot":
        path = f"spot/monthly/klines/{symbol}/{interval}"
    elif market == "futures_um":
        path = f"futures/um/monthly/klines/{symbol}/{interval}"
    else:
        raise ValueError("market must be 'spot' or 'futures_um'")
    return f"{BASE_URL}/{path}/{symbol}-{interval}-{year_month}.zip"


def _download_month(symbol: str, market: str, interval: str, year_month: str, session: requests.Session) -> pd.DataFrame | None:
    url = _month_url(symbol, market, interval, year_month)
    resp = session.get(url, timeout=30)
    if resp.status_code != 200:
        return None  # not published yet (e.g. current/most-recent month) -- skip, not an error

    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        csv_name = zf.namelist()[0]
        with zf.open(csv_name) as f:
            first_line = f.readline()
    has_header = not first_line.split(b",")[0].strip().isdigit()

    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        with zf.open(zf.namelist()[0]) as f:
            df = pd.read_csv(f, header=0 if has_header else None, names=KLINE_COLUMNS)

    return df


def download_klines(
    symbol: str = "BTCUSDT",
    market: str = "futures_um",
    interval: str = "1m",
    start_year_month: str = "2020-01",
    end_year_month: str | None = None,
) -> pd.DataFrame:
    """
    Downloads every monthly archive in [start_year_month, end_year_month]
    (default end: current month) and concatenates them into one dataframe --
    DatetimeIndex (UTC, named 'timestamp'), columns open/high/low/close/volume.
    Months not yet published by Binance (typically the most recent 1-2) are
    skipped with a printed note, not an error.
    """
    session = requests.Session()
    frames = []
    months = list(_month_range(start_year_month, end_year_month))

    for ym in tqdm(months, desc=f"Downloading {symbol} {market} {interval}"):
        df_month = _download_month(symbol, market, interval, ym, session)
        if df_month is None:
            print(f"  (skipped {ym} -- not published yet)")
            continue
        frames.append(df_month)

    if not frames:
        raise RuntimeError("No months downloaded -- check symbol/market/date range.")

    out = pd.concat(frames, ignore_index=True)
    out["timestamp"] = pd.to_datetime(out["open_time"], unit="ms", utc=True)
    out = out.set_index("timestamp")[["open", "high", "low", "close", "volume"]]
    out = out[~out.index.duplicated(keep="last")].sort_index()
    return out


if __name__ == "__main__":
    import settings

    SYMBOL = "BTCUSDT"
    MARKET = "futures_um"  # 'futures_um' (perpetual, matches Delta futures) or 'spot'
    START_YEAR_MONTH = "2020-01"

    df_binance = download_klines(symbol=SYMBOL, market=MARKET, start_year_month=START_YEAR_MONTH)
    print(df_binance.shape, df_binance.index.min(), "->", df_binance.index.max())

    out_path = Path(settings.DATABASE_DIR) / "previous" / f"binance_{SYMBOL.lower()}_{MARKET}_{'1m'}.parquet"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    df_binance.to_parquet(out_path)
    print("saved:", out_path)
