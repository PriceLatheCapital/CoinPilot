"""
Generic "what happens after entry" evaluation tool.

Works on any trades_df with Entry_Time / Entry_Price / Side columns -- not
specific to the EMA200/50 pullback strategy. Feed it trades from any other
strategy notebook and it works the same way.

Typical use:
    horizon_returns = compute_trade_horizon_returns(trades_df, df_1m)
    variable_effect_table(trades_df, horizon_returns, 'Segment_Move_%')
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from python_classes.binning import make_groups

DEFAULT_HORIZONS_MIN = [5, 10, 15, 20, 25, 30, 35, 45, 50, 60, 90, 120, 150,180,210,240,300,360,420,480,540,600]


def _horizon_label(minutes: int) -> str:
    if minutes < 60:
        return f"{minutes}m"
    hours, rem = divmod(minutes, 60)
    return f"{hours}h" if rem == 0 else f"{hours}h{rem}m"


# ---------------------------------------------------------------------------
# 1. Per-trade, per-horizon movement -- the raw material everything else uses.
# ---------------------------------------------------------------------------

def compute_trade_horizon_returns(
    trades_df: pd.DataFrame,
    price_df: pd.DataFrame,
    horizons_minutes=DEFAULT_HORIZONS_MIN,
    entry_col: str = "Entry_Time",
    entry_price_col: str = "Entry_Price",
    side_col: str = "Side",
    price_col: str = "close",
) -> pd.DataFrame:
    """
    Direction-adjusted % return using the closest available price at
    (entry_time + horizon), for every trade and every horizon. Positive =
    moved in the trade's favor. `price_df` should be fine-grained (1m) OHLC.
    """
    prices = price_df[price_col].sort_index()
    is_long = trades_df[side_col].str.lower() == "long"
    entry_price = trades_df[entry_price_col].to_numpy(dtype=float)

    out = pd.DataFrame(index=trades_df.index)
    for h in horizons_minutes:
        target_times = trades_df[entry_col] + pd.Timedelta(minutes=h)
        snapshot = prices.asof(target_times).to_numpy(dtype=float)
        long_ret = (snapshot / entry_price - 1) * 100
        short_ret = (entry_price / snapshot - 1) * 100
        out[_horizon_label(h)] = np.where(is_long, long_ret, short_ret)
    return out


def compute_trade_horizon_mfe_mae(
    trades_df: pd.DataFrame,
    price_df: pd.DataFrame,
    horizons_minutes=DEFAULT_HORIZONS_MIN,
    entry_col: str = "Entry_Time",
    entry_price_col: str = "Entry_Price",
    side_col: str = "Side",
) -> tuple:
    """
    Max favorable / adverse excursion (%) reached *by* each horizon -- the best
    and worst the trade had done up to that point, not just the exact-minute
    snapshot compute_trade_horizon_returns gives you.
    """
    mfe = pd.DataFrame(index=trades_df.index)
    mae = pd.DataFrame(index=trades_df.index)

    for h in horizons_minutes:
        mfe_vals, mae_vals = [], []
        for _, row in trades_df.iterrows():
            entry_time = row[entry_col]
            entry_price = row[entry_price_col]
            side = row[side_col].lower()
            window = price_df.loc[entry_time: entry_time + pd.Timedelta(minutes=h)]
            if window.empty:
                mfe_vals.append(np.nan)
                mae_vals.append(np.nan)
                continue
            if side == "long":
                mfe_vals.append((window["high"].max() / entry_price - 1) * 100)
                mae_vals.append((1 - window["low"].min() / entry_price) * 100)
            else:
                mfe_vals.append((1 - window["low"].min() / entry_price) * 100)
                mae_vals.append((window["high"].max() / entry_price - 1) * 100)
        mfe[_horizon_label(h)] = mfe_vals
        mae[_horizon_label(h)] = mae_vals
    return mfe, mae


# ---------------------------------------------------------------------------
# 2. Bin trades by any variable, show the effect at every horizon.
# ---------------------------------------------------------------------------

def _profit_factor(returns: pd.Series) -> float:
    gains = returns[returns > 0].sum()
    losses = returns[returns < 0].sum()
    if losses == 0:
        return np.inf if gains > 0 else np.nan
    return round(gains / abs(losses), 2)


METRIC_FUNCS = {
    "profit_factor": _profit_factor,
    "win_rate": lambda r: round(100 * (r > 0).mean(), 1),
    "avg_move_pct": lambda r: round(r.mean(), 3),
    "median_move_pct": lambda r: round(r.median(), 3),
    "size": lambda r: int(r.count()),
}


def variable_effect_table(
    trades_df: pd.DataFrame,
    horizon_returns: pd.DataFrame,
    variable_col: str,
    metric: str = "profit_factor",
    n_bins: int = 4,
) -> pd.DataFrame:
    """
    The core tool: rows = horizon, columns = variable bins, values = `metric`.
    `horizon_returns` is the output of compute_trade_horizon_returns (or the
    mfe/mae frames) -- must share trades_df's index.
    """
    groups = make_groups(trades_df[variable_col], n_bins)
    metric_fn = METRIC_FUNCS[metric]

    combined = horizon_returns.copy()
    combined["_bin"] = groups.values
    table = combined.groupby("_bin", observed=True)[list(horizon_returns.columns)].agg(metric_fn)
    return table.T


def variable_effect_full(
    trades_df: pd.DataFrame,
    horizon_returns: pd.DataFrame,
    variable_col: str,
    n_bins: int = 4,
) -> pd.DataFrame:
    """Long-format detail: every metric, every horizon, every bin -- for digging deeper."""
    groups = make_groups(trades_df[variable_col], n_bins)
    combined = horizon_returns.copy()
    combined["_bin"] = groups.values

    rows = []
    for horizon_col in horizon_returns.columns:
        for bin_val, series in combined.groupby("_bin", observed=True)[horizon_col]:
            rows.append({
                "horizon": horizon_col,
                "bin": bin_val,
                **{m: fn(series) for m, fn in METRIC_FUNCS.items()},
            })
    return pd.DataFrame(rows)


def style_effect_table(table: pd.DataFrame, cmap: str = "RdYlGn"):
    """Heatmap-style display, same idea as a manual conditional-format table."""
    return table.style.background_gradient(cmap=cmap, axis=None).format("{:.2f}")
