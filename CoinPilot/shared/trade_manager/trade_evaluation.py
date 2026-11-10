"""Variable-importance tools for any strategy's trades. Pure pandas, no I/O.

Ported from the research code (python_classes/trade_evaluation.py + binning.py)
so CoinPilot notebooks don't import the old research package. Same functions,
same outputs, plus outcome tables built on the REAL backtest result of each
trade (net PnL, R multiple) rather than only fixed-minute price snapshots.

Two complementary views of "does this variable matter":
  1. what happens after entry, minute by minute -- compute_trade_horizon_returns
     + variable_effect_table (Abhi's original tool; independent of the exits)
  2. what the trade actually made with the real stop / target / trailing exit --
     trade_outcome_table + variable_importance

Trades need Entry_Time / Entry_Price / Side (Long|Short) for view 1, and
net_pnl / r_multiple for view 2.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

DEFAULT_HORIZONS_MIN = [5, 10, 15, 20, 25, 30, 35, 45, 50, 60, 90, 120, 150, 180, 210, 240, 300, 360, 420, 480,
                        540, 600]


def make_groups(series: pd.Series, n_buckets: int = 5):
    """Quantile-cut a continuous variable, or group by raw value when it is
    categorical / low-cardinality (a boolean flag, a side, a session label)."""
    is_categorical = not pd.api.types.is_numeric_dtype(series) or pd.api.types.is_bool_dtype(series) \
        or series.nunique() <= n_buckets
    if is_categorical:
        return series.astype(object).where(series.notna(), "n/a")
    return pd.qcut(series, n_buckets, duplicates="drop").astype(object).where(series.notna(), "n/a")


def _horizon_label(minutes: int) -> str:
    if minutes < 60:
        return f"{minutes}m"
    hours, rem = divmod(minutes, 60)
    return f"{hours}h" if rem == 0 else f"{hours}h{rem}m"


# ---------------------------------------------------------------- 1. after-entry horizons
def compute_trade_horizon_returns(trades, price_df, horizons_minutes=DEFAULT_HORIZONS_MIN, entry_col="Entry_Time",
                                  entry_price_col="Entry_Price", side_col="Side", price_col="close"):
    """Direction-adjusted % return at (entry + horizon) for every trade; positive = moved in the trade's favour."""
    prices = price_df[price_col].sort_index()
    is_long = trades[side_col].str.lower() == "long"
    entry_price = trades[entry_price_col].to_numpy(dtype=float)
    out = pd.DataFrame(index=trades.index)
    for h in horizons_minutes:
        snap = prices.asof(trades[entry_col] + pd.Timedelta(minutes=h)).to_numpy(dtype=float)
        out[_horizon_label(h)] = np.where(is_long, (snap / entry_price - 1) * 100, (entry_price / snap - 1) * 100)
    return out


def compute_trade_horizon_mfe_mae(trades, price_df, horizons_minutes=(15, 30, 60, 120, 240), entry_col="Entry_Time",
                                  entry_price_col="Entry_Price", side_col="Side"):
    """Best (MFE) / worst (MAE) excursion in % reached BY each horizon."""
    mfe = pd.DataFrame(index=trades.index)
    mae = pd.DataFrame(index=trades.index)
    for h in horizons_minutes:
        f, a = [], []
        for _, row in trades.iterrows():
            w = price_df.loc[row[entry_col]: row[entry_col] + pd.Timedelta(minutes=h)]
            if w.empty:
                f.append(np.nan)
                a.append(np.nan)
                continue
            p = row[entry_price_col]
            if str(row[side_col]).lower() == "long":
                f.append((w["high"].max() / p - 1) * 100)
                a.append((1 - w["low"].min() / p) * 100)
            else:
                f.append((1 - w["low"].min() / p) * 100)
                a.append((w["high"].max() / p - 1) * 100)
        mfe[_horizon_label(h)] = f
        mae[_horizon_label(h)] = a
    return mfe, mae


def _profit_factor(r):
    gains, losses = r[r > 0].sum(), r[r < 0].sum()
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


def variable_effect_table(trades, horizon_returns, variable_col, metric="profit_factor", n_bins=4):
    """Rows = horizon, columns = variable bins, values = metric."""
    combined = horizon_returns.copy()
    combined["_bin"] = make_groups(trades[variable_col], n_bins).values
    return combined.groupby("_bin", observed=True)[list(horizon_returns.columns)].agg(METRIC_FUNCS[metric]).T


def variable_effect_full(trades, horizon_returns, variable_col, n_bins=4):
    """Long format: every metric x horizon x bin."""
    combined = horizon_returns.copy()
    combined["_bin"] = make_groups(trades[variable_col], n_bins).values
    rows = []
    for h in horizon_returns.columns:
        for b, s in combined.groupby("_bin", observed=True)[h]:
            rows.append({"horizon": h, "bin": b, **{m: fn(s) for m, fn in METRIC_FUNCS.items()}})
    return pd.DataFrame(rows)


def style_effect_table(table, cmap="RdYlGn"):
    return table.style.background_gradient(cmap=cmap, axis=None).format("{:.2f}")


# ---------------------------------------------------------------- 2. real outcomes
def trade_outcome_table(trades, variable_col, n_bins=4, pnl_col="net_pnl", r_col="r_multiple", points_col="points"):
    """One row per bin of `variable_col`: trades, win rate, profit factor, avg R, avg points, net PnL --
    measured on what each trade ACTUALLY made with the strategy's stop / target / trailing exit."""
    g = trades.assign(_bin=make_groups(trades[variable_col], n_bins).values).groupby("_bin", observed=True, sort=True)
    out = pd.DataFrame({
        "trades": g.size(),
        "win_rate_%": g[pnl_col].apply(lambda s: round(100 * (s > 0).mean(), 1)),
        "profit_factor": g[pnl_col].apply(_profit_factor),
        "avg_R": g[r_col].mean().round(2) if r_col in trades else np.nan,
        "avg_points": g[points_col].mean().round(0) if points_col in trades else np.nan,
        "net_pnl": g[pnl_col].sum().round(2),
    })
    out.index.name = variable_col
    return out


def variable_importance(trades, features, n_bins=4, r_col="r_multiple", min_bin_trades=15):
    """Rank features by how strongly they separate good trades from bad ones.

    For each feature: bin it (quantiles / raw categories), keep bins with at least
    `min_bin_trades`, then report the spread of average R between the best and the
    worst bin, the profit factor of each extreme, and a rank correlation (Spearman)
    between the raw feature and R for numeric features. A large spread on thin
    bins is noise -- read `worst_bin_n` / `best_bin_n` before trusting a row."""
    rows = []
    for f in features:
        s = trades[f]
        if s.notna().sum() < 2 * min_bin_trades:
            continue
        tab = trades.assign(_bin=make_groups(s, n_bins).values).groupby("_bin", observed=True)
        stats = pd.DataFrame({"n": tab.size(), "avg_R": tab[r_col].mean(),
                              "pf": tab["net_pnl"].apply(_profit_factor)})
        stats = stats[stats["n"] >= min_bin_trades]
        if len(stats) < 2:
            continue
        best, worst = stats["avg_R"].idxmax(), stats["avg_R"].idxmin()
        numeric = pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s) and s.nunique() > n_bins
        rows.append({
            "feature": f, "bins_used": len(stats), "R_spread": stats["avg_R"].max() - stats["avg_R"].min(),
            "best_bin": str(best), "best_bin_avg_R": stats.loc[best, "avg_R"], "best_bin_pf": stats.loc[best, "pf"],
            "best_bin_n": int(stats.loc[best, "n"]),
            "worst_bin": str(worst), "worst_bin_avg_R": stats.loc[worst, "avg_R"], "worst_bin_pf": stats.loc[worst, "pf"],
            "worst_bin_n": int(stats.loc[worst, "n"]),
            "spearman_vs_R": s.rank().corr(trades[r_col].rank()) if numeric else np.nan,     # rank corr, no scipy
        })
    return pd.DataFrame(rows).sort_values("R_spread", ascending=False).reset_index(drop=True).round(3)
