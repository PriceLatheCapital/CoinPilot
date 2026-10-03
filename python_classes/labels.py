"""
Forward-return labels for the feature evaluation harness.

Percentage-based so they're comparable regardless of price level or symbol.
Fixed-horizon only for now -- a triple-barrier label (first-touch of a
take-profit/stop-loss within N bars) is more realistic for an intraday
strategy but needs a proper sequential scan to get the touch order right;
worth adding once the fixed-horizon pass has told us which features are
even worth building a barrier around.
"""

from __future__ import annotations

import pandas as pd

# Default horizons for 5-minute bars: name -> bars ahead.
DEFAULT_HORIZONS_5M = {"15m": 3, "30m": 6, "1h": 12, "2h": 24, "4h": 48}


def add_forward_returns(df: pd.DataFrame, horizons: dict[str, int] = None) -> pd.DataFrame:
    """
    horizons: {"1h": 12, ...} -- name -> number of bars ahead. Defaults to
    DEFAULT_HORIZONS_5M (assumes 5-minute bars; pass your own dict for other timeframes).

    Returns fwd_ret_<name>_pct columns aligned to df.index. The last
    max(horizons.values()) rows are NaN (no future data yet) -- the evaluation
    functions drop NaNs pairwise, so no need to trim manually.
    """
    horizons = horizons or DEFAULT_HORIZONS_5M
    close = df["close"]
    feats = {
        f"fwd_ret_{name}_pct": (close.shift(-bars) / close - 1) * 100
        for name, bars in horizons.items()
    }
    return pd.DataFrame(feats, index=df.index)
