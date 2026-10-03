"""
Feature library for intraday research.

Each function below is small and single-purpose: it takes an OHLCV dataframe
(DatetimeIndex, columns open/high/low/close/volume, plus any EMA_<n> columns
already added by add_ema_columns) and returns a DataFrame of one or more new
columns aligned to the same index. That makes each one independently testable
and inspectable in isolation -- the point is to never again have to re-run a
whole notebook to check one variable.

compute_all_features() assembles everything via FEATURE_BUILDERS. Adding a new
variable to the whole panel is: write a small function like the ones below,
append it to FEATURE_BUILDERS.
"""

from __future__ import annotations

import pandas as pd
import pandas_ta as ta

from python_classes.utils import get_session_vectorized, add_elephant_edge_levels

EMA_LENGTHS = (9, 20, 33, 50, 89, 200)


# ---------------------------------------------------------------------------
# EMA family
# ---------------------------------------------------------------------------

def add_ema_columns(df: pd.DataFrame, lengths=EMA_LENGTHS) -> pd.DataFrame:
    """Raw EMA_<n> columns (pandas_ta), the basis every other EMA feature builds on."""
    out = df.copy()
    for n in lengths:
        out[f"EMA_{n}"] = ta.ema(out["close"], n)
    return out


def ema_distance_features(df: pd.DataFrame, lengths=EMA_LENGTHS) -> pd.DataFrame:
    """% distance of close from each EMA -- stationary, comparable across BTC's price history."""
    feats = {
        f"dist_ema_{n}_pct": (df["close"] - df[f"EMA_{n}"]) / df[f"EMA_{n}"] * 100
        for n in lengths
    }
    return pd.DataFrame(feats, index=df.index)


def ema_stack_features(df: pd.DataFrame, lengths=EMA_LENGTHS) -> pd.DataFrame:
    """Adjacent-pair ordering booleans + full bull/bear stack flags."""
    cols = [f"EMA_{n}" for n in lengths]
    pair_df = pd.DataFrame(
        {f"{a}_gt_{b}": df[a] > df[b] for a, b in zip(cols, cols[1:])},
        index=df.index,
    )
    pair_df["full_bull_stack"] = pair_df.all(axis=1)
    pair_df["full_bear_stack"] = pd.concat(
        [df[a] < df[b] for a, b in zip(cols, cols[1:])], axis=1
    ).all(axis=1)
    return pair_df


def ema_slope_features(df: pd.DataFrame, lengths=EMA_LENGTHS, bars: int = 5) -> pd.DataFrame:
    """Rate of change of each EMA line itself -- trend-line momentum, not price momentum."""
    feats = {
        f"ema_{n}_slope_pct": df[f"EMA_{n}"].pct_change(bars) * 100
        for n in lengths
    }
    return pd.DataFrame(feats, index=df.index)


# ---------------------------------------------------------------------------
# RSI
# ---------------------------------------------------------------------------

def rsi_features(df: pd.DataFrame, lengths=(7, 14)) -> pd.DataFrame:
    feats = {f"rsi_{n}": ta.rsi(df["close"], n) for n in lengths}
    return pd.DataFrame(feats, index=df.index)


# ---------------------------------------------------------------------------
# Calendar + session (session reuses your existing get_session_vectorized)
# ---------------------------------------------------------------------------

def calendar_features(df: pd.DataFrame) -> pd.DataFrame:
    idx = df.index
    return pd.DataFrame(
        {
            "day_of_week": idx.dayofweek,
            "day_of_month": idx.day,
            "hour_of_day": idx.hour,
            "is_weekend": idx.dayofweek >= 5,
        },
        index=idx,
    )


def session_features(df: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({"session": get_session_vectorized(df.index.hour)}, index=df.index)


# ---------------------------------------------------------------------------
# Volatility / volume
# ---------------------------------------------------------------------------

def volatility_features(df: pd.DataFrame, atr_length: int = 14) -> pd.DataFrame:
    feats = {
        "atr_pct": ta.atr(df["high"], df["low"], df["close"], length=atr_length) / df["close"] * 100,
        "range_pct": (df["high"] - df["low"]) / df["close"] * 100,
        "body_pct": (df["close"] - df["open"]) / df["close"] * 100,
    }
    return pd.DataFrame(feats, index=df.index)


def volume_features(df: pd.DataFrame, lookback_bars: int = 288) -> pd.DataFrame:
    """lookback_bars default = 288 = 24h of 5-minute bars."""
    roll_mean = df["volume"].rolling(lookback_bars, min_periods=lookback_bars // 4).mean()
    roll_std = df["volume"].rolling(lookback_bars, min_periods=lookback_bars // 4).std()
    feats = {
        "rvol_24h": df["volume"] / roll_mean,
        "vol_zscore_24h": (df["volume"] - roll_mean) / roll_std,
    }
    return pd.DataFrame(feats, index=df.index)


# ---------------------------------------------------------------------------
# Rolling high/low (donchian-style) + momentum
# ---------------------------------------------------------------------------

def donchian_features(df: pd.DataFrame, lookbacks=(20, 50, 100)) -> pd.DataFrame:
    feats = {}
    for n in lookbacks:
        roll_high = df["high"].rolling(n).max()
        roll_low = df["low"].rolling(n).min()
        feats[f"dist_from_high_{n}_pct"] = (df["close"] - roll_high) / roll_high * 100
        feats[f"dist_from_low_{n}_pct"] = (df["close"] - roll_low) / roll_low * 100
    return pd.DataFrame(feats, index=df.index)


def momentum_features(df: pd.DataFrame, lookbacks_bars=(3, 12, 48)) -> pd.DataFrame:
    feats = {f"roc_{n}bar_pct": df["close"].pct_change(n) * 100 for n in lookbacks_bars}
    return pd.DataFrame(feats, index=df.index)


def macd_features(df: pd.DataFrame, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.DataFrame:
    macd = ta.macd(df["close"], fast=fast, slow=slow, signal=signal)
    hist_col = [c for c in macd.columns if c.startswith("MACDh")][0]
    feats = {"macd_hist_pct": macd[hist_col] / df["close"] * 100}
    return pd.DataFrame(feats, index=df.index)


# ---------------------------------------------------------------------------
# Session-relative levels (reuses your existing add_elephant_edge_levels)
# ---------------------------------------------------------------------------

def session_level_features(df: pd.DataFrame, levels_csv: str = "25,35,63,74,85", lookback: int = 60) -> pd.DataFrame:
    """Distance from session open + every up_/dn_ Elephant Edge level, via the existing function."""
    leveled = add_elephant_edge_levels(df, lookback=lookback, levels_csv=levels_csv)
    feats = {"dist_from_sess_open_pct": (df["close"] - leveled["sess_open"]) / leveled["sess_open"] * 100}
    for col in leveled.columns:
        if col.startswith("up_") or col.startswith("dn_"):
            safe_name = col.replace("%", "pct").replace(".", "_")
            feats[f"dist_from_{safe_name}"] = (df["close"] - leveled[col]) / leveled[col] * 100
    return pd.DataFrame(feats, index=df.index)


def session_vwap_features(df: pd.DataFrame) -> pd.DataFrame:
    """Distance from cumulative session (UTC calendar-day) VWAP."""
    date_key = df.index.date
    typical_price = (df["high"] + df["low"] + df["close"]) / 3
    cum_pv = (typical_price * df["volume"]).groupby(date_key).cumsum()
    cum_vol = df["volume"].groupby(date_key).cumsum()
    vwap = cum_pv / cum_vol
    return pd.DataFrame({"dist_from_session_vwap_pct": (df["close"] - vwap) / vwap * 100}, index=df.index)


# ---------------------------------------------------------------------------
# Registry + orchestrator
# ---------------------------------------------------------------------------

FEATURE_BUILDERS = [
    ema_distance_features,
    ema_stack_features,
    ema_slope_features,
    rsi_features,
    calendar_features,
    session_features,
    volatility_features,
    volume_features,
    donchian_features,
    momentum_features,
    macd_features,
    session_level_features,
    session_vwap_features,
]


def compute_all_features(df: pd.DataFrame) -> pd.DataFrame:
    """
    Builds the full feature panel for an OHLCV dataframe (as returned by
    Futures1MReader.resample_ohlcv). Adds EMA_<n> columns first since several
    builders depend on them, then runs every function in FEATURE_BUILDERS and
    concatenates the results alongside the raw OHLCV columns.
    """
    with_emas = add_ema_columns(df)
    frames = [with_emas[["open", "high", "low", "close", "volume"]]]
    for builder in FEATURE_BUILDERS:
        frames.append(builder(with_emas))
    return pd.concat(frames, axis=1)
