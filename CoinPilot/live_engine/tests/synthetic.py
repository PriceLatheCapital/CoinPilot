"""Synthetic 1-minute BTC-like data for offline tests (no network)."""

import numpy as np
import pandas as pd


def synthetic_minutes(days=20, seed=7, start="2026-08-01", gaps=0):
    rng = np.random.default_rng(seed)
    n = days * 1440
    idx = pd.date_range(start, periods=n, freq="1min", tz="UTC")
    # regime-switching drift so EMA200/EMA50 segments actually form
    drift = np.repeat(rng.normal(0, 6, n // 240 + 1), 240)[:n]
    steps = drift + rng.normal(0, 25, n)
    close = 60000 + np.cumsum(steps)
    open_ = np.r_[close[0], close[:-1]]
    high = np.maximum(open_, close) + rng.uniform(0, 20, n)
    low = np.minimum(open_, close) - rng.uniform(0, 20, n)
    df = pd.DataFrame({"open": open_, "high": high, "low": low, "close": close,
                       "volume": rng.uniform(1, 10, n)}, index=idx)
    if gaps:
        drop = rng.choice(n, size=gaps, replace=False)
        df = df.drop(df.index[drop])
    return df
