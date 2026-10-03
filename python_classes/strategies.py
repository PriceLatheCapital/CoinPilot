"""
Strategy logic relocated here (unchanged, aside from one additive column) from
strategy_segment_rise_btc_200_50.ipynb / btc_fvg_strategy.ipynb so it can be
imported instead of re-pasted, and so trade_context.py / trade_evaluation.py
can build on top of it.

Strategy: EMA200 -> EMA50 pullback continuation.
  1. Price touches EMA200 (15m) -> a "segment" starts, side = long/short depending
     on which way close is relative to EMA200.
  2. The segment must move far enough (min_segment_move_pct), with enough
     green/red candles, and EMA50 has to be on the correct side of EMA200
     (ema_structure_ok) before a pullback is eligible.
  3. Price pulls back to touch EMA50 -> that candle becomes the waiting_breakout
     signal (replaced by a better one if a tighter pullback candle shows up).
  4. Entry triggers on a breakout beyond the signal candle's high/low.

Changes from the original (all additive -- default behavior is unchanged):
  - `Segment_Extreme_Price` (the segment's highest_high for longs / lowest_low
    for shorts) is now exposed in the trade output. It was already being
    tracked internally; it just wasn't returned.
  - `Segment_Condition_Met_Time`: the first candle where the segment's move/
    candle-count/EMA-structure requirement is actually satisfied.
  - `allow_hammer_signal` (default False): optionally accepts a wrong-colored
    but big-enough rejection candle (hammer/shooting star) as the pullback
    signal too, not just a green/red candle matching the segment's side.
    `Signal_Is_Hammer` on the trade output flags when this is what happened.
    Detection itself is vectorized (`add_hammer_flags`, run once on
    df_15_with_levels beforehand) -- this function only reads the resulting
    `is_lower_hammer` / `is_upper_hammer` columns, it doesn't compute them.
  - `require_ema_50_5_entry_confirmation` (default False): a breakout only
    actually takes the trade if it also confirms on the 5-minute chart
    (see `ema_confirms_entry`). Needs `df_5m`.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pandas_ta as ta


def add_hammer_flags(df, atr_length=14, wick_ratio_min=0.5, min_range_atr_mult=1.0):
    """
    Vectorized (no .apply, no per-row loop). Adds two boolean columns:
      is_lower_hammer -- long lower wick, bullish rejection (a valid Long
                          pullback signal even on a red candle)
      is_upper_hammer -- long upper wick, bearish rejection (a valid Short
                          pullback signal even on a green candle)
    "Big enough" = the relevant wick is at least `wick_ratio_min` of the
    candle's total range, AND the candle's total range is at least
    `min_range_atr_mult` times its `atr_length`-period ATR (so "big" scales
    with recent volatility, not a fixed point value).

    Call this on df_15_with_levels BEFORE passing it to
    generate_ema200_ema50_segment_trades(..., allow_hammer_signal=True) --
    the strategy function reads these two columns directly; it does not
    compute hammer detection itself.
    """
    out = df.copy()
    atr = ta.atr(out["high"], out["low"], out["close"], length=atr_length)
    rng = out["high"] - out["low"]
    lower_wick = np.minimum(out["open"], out["close"]) - out["low"]
    upper_wick = out["high"] - np.maximum(out["open"], out["close"])

    big_enough = (rng > 0) & atr.notna() & (atr > 0) & (rng >= min_range_atr_mult * atr)
    out["is_lower_hammer"] = big_enough & ((lower_wick / rng) >= wick_ratio_min)
    out["is_upper_hammer"] = big_enough & ((upper_wick / rng) >= wick_ratio_min)
    return out


def ema_confirms_entry(entry_time, side, df_fast, fast_ema_col, slow_ema_col, window_minutes):
    """
    Entry-quality check on a fast timeframe (e.g. 5m): scans the entry
    candle's window (entry_time to entry_time + window_minutes) for any of:
      - a close beyond fast_ema_col in the trade's direction, OR
      - a touch of slow_ema_col at any point, OR
      - a close at/beyond slow_ema_col, colored in the trade's direction.
    True if any hold. False means price closed in the ambiguous zone between
    the two EMAs without ever reaching either boundary convincingly -- the
    case that can bounce back to slow_ema_col and tag the stop before
    reversing in the trade's favor.
    """
    window = df_fast.loc[entry_time: entry_time + pd.Timedelta(minutes=window_minutes)]
    if window.empty:
        return False

    touched_slow = ((window["high"] >= window[slow_ema_col]) & (window["low"] <= window[slow_ema_col])).any()
    if side == "long":
        closed_beyond_fast = (window["close"] > window[fast_ema_col]).any()
        closed_at_slow_colored = ((window["close"] >= window[slow_ema_col]) & (window["close"] > window["open"])).any()
    else:
        closed_beyond_fast = (window["close"] < window[fast_ema_col]).any()
        closed_at_slow_colored = ((window["close"] <= window[slow_ema_col]) & (window["close"] < window["open"])).any()

    return bool(closed_beyond_fast or touched_slow or closed_at_slow_colored)


def near_touch_ema(high, low, ema, tolerance_points=None, tolerance_pct=None):
    if tolerance_points is not None:
        tolerance = tolerance_points
    elif tolerance_pct is not None:
        tolerance = ema * tolerance_pct / 100
    else:
        tolerance = 0

    return high >= ema - tolerance and low <= ema + tolerance


def calculate_previous_price_moves(df, current_position, reference_price, hours_list=(1, 4, 8)):
    """
    How far price moved above and below `reference_price` during the previous
    1/4/8 hours (excluding the current candle).
    """
    result = {}
    current_time = df.index[current_position]
    previous_data = df.iloc[:current_position]

    for hours in hours_list:
        start_time = current_time - pd.Timedelta(hours=hours)
        window_data = previous_data.loc[previous_data.index >= start_time]
        prefix = f"Previous_{hours}H"

        if window_data.empty:
            result[f"{prefix}_High"] = np.nan
            result[f"{prefix}_Low"] = np.nan
            result[f"{prefix}_Up_%"] = np.nan
            result[f"{prefix}_Down_%"] = np.nan
            result[f"{prefix}_Candles"] = 0
            continue

        previous_high = window_data["high"].max()
        previous_low = window_data["low"].min()

        result[f"{prefix}_High"] = previous_high
        result[f"{prefix}_Low"] = previous_low
        result[f"{prefix}_Up_%"] = (previous_high - reference_price) / reference_price * 100
        result[f"{prefix}_Down_%"] = (reference_price - previous_low) / reference_price * 100
        result[f"{prefix}_Candles"] = len(window_data)

    return result


def generate_ema200_ema50_segment_trades(
    df_15_with_levels,
    min_segment_move_pct=2.0,
    min_green_candles=5,
    min_red_candles=5,
    breakout_buffer=0,
    ema50_tolerance_points=40,
    allow_hammer_signal=False,
    require_ema_50_5_entry_confirmation=False,
    df_5m=None,
    ema_50_5_entry_confirmation_window_minutes=14,
):
    """
    Generate EMA200-to-EMA50 pullback-continuation trades. See module docstring.

    allow_hammer_signal (default False -- existing behavior unchanged unless
    turned on): normally the pullback signal candle must be colored in the
    segment's direction (green for long, red for short). When True, a
    wrong-colored candle still counts as a valid signal if it's a big enough
    rejection candle against the pullback (a red candle with a long lower wick
    for a long segment, or a green candle with a long upper wick for a short
    segment). This function does NOT compute that itself -- it reads two
    precomputed boolean columns, `is_lower_hammer` / `is_upper_hammer`, off
    `df_15_with_levels`. Call `add_hammer_flags(df_15_with_levels)` first to
    add them (vectorized, tune `wick_ratio_min` / `min_range_atr_mult` there).

    require_ema_50_5_entry_confirmation (default False -- existing behavior
    unchanged unless turned on): a breakout beyond the signal candle only
    actually takes the trade if it also confirms on the 5-minute chart, via
    `ema_confirms_entry` (see its docstring) -- close beyond EMA50(5m) in the
    trade's direction, OR EMA200(5m) touched, OR a colored close at/beyond
    EMA200(5m). If the breakout fires but doesn't confirm, no trade is taken
    on that candle, but the setup is NOT abandoned -- the same waiting_breakout
    stays active so a later candle can still confirm (or a better signal
    candle can still replace it, same as always). Requires `df_5m` (a 5-minute
    OHLC dataframe with EMA50/EMA200 columns, e.g. df_5_with_levels).
    """

    df = df_15_with_levels.copy()

    if not isinstance(df.index, pd.DatetimeIndex):
        raise TypeError("The DataFrame index must be a pandas DatetimeIndex.")

    df = df.sort_index()

    required_columns = {"open", "high", "low", "close", "EMA200", "EMA50"}
    missing_columns = required_columns.difference(df.columns)
    if missing_columns:
        raise ValueError(f"Missing required columns: {sorted(missing_columns)}")

    if require_ema_50_5_entry_confirmation:
        if df_5m is None:
            raise ValueError("df_5m is required when require_ema_50_5_entry_confirmation=True")
        missing_5m = {"open", "high", "low", "close", "EMA200", "EMA50"}.difference(df_5m.columns)
        if missing_5m:
            raise ValueError(f"df_5m missing required columns: {sorted(missing_5m)}")

    if allow_hammer_signal:
        missing_hammer_cols = {"is_lower_hammer", "is_upper_hammer"}.difference(df.columns)
        if missing_hammer_cols:
            raise ValueError(
                f"allow_hammer_signal=True requires precomputed columns {sorted(missing_hammer_cols)} "
                "on df_15_with_levels -- call add_hammer_flags(df_15_with_levels) first."
            )

    trades = []
    segment = None
    waiting_breakout = None

    for i, (index, row) in enumerate(df.iterrows()):
        o, h, l, c = row["open"], row["high"], row["low"], row["close"]
        ema200, ema50 = row["EMA200"], row["EMA50"]

        if pd.isna(ema200) or pd.isna(ema50):
            continue

        touched_200 = h >= ema200 and l <= ema200
        touched_50 = near_touch_ema(high=h, low=l, ema=ema50, tolerance_points=ema50_tolerance_points)
        green = c > o
        red = c < o

        is_lower_hammer = bool(row["is_lower_hammer"]) if allow_hammer_signal else False
        is_upper_hammer = bool(row["is_upper_hammer"]) if allow_hammer_signal else False

        # EMA200 touched: begin a fresh segment
        if touched_200:
            side = "long" if c >= ema200 else "short"
            previous_moves = calculate_previous_price_moves(
                df=df, current_position=i, reference_price=ema200, hours_list=(1, 4, 8)
            )
            segment = {
                "side": side,
                "touch_200_time": index,
                "touch_200_price": ema200,
                "highest_high": h,
                "lowest_low": l,
                "green_count": 1 if green else 0,
                "red_count": 1 if red else 0,
                "total_candles": 1,
                "max_move_pct": 0,
                "previous_1h_high": previous_moves["Previous_1H_High"],
                "previous_1h_low": previous_moves["Previous_1H_Low"],
                "previous_1h_up_pct": previous_moves["Previous_1H_Up_%"],
                "previous_1h_down_pct": previous_moves["Previous_1H_Down_%"],
                "previous_1h_candles": previous_moves["Previous_1H_Candles"],
                "previous_4h_high": previous_moves["Previous_4H_High"],
                "previous_4h_low": previous_moves["Previous_4H_Low"],
                "previous_4h_up_pct": previous_moves["Previous_4H_Up_%"],
                "previous_4h_down_pct": previous_moves["Previous_4H_Down_%"],
                "previous_4h_candles": previous_moves["Previous_4H_Candles"],
                "previous_8h_high": previous_moves["Previous_8H_High"],
                "previous_8h_low": previous_moves["Previous_8H_Low"],
                "previous_8h_up_pct": previous_moves["Previous_8H_Up_%"],
                "previous_8h_down_pct": previous_moves["Previous_8H_Down_%"],
                "previous_8h_candles": previous_moves["Previous_8H_Candles"],
                "condition_met_time": None,
            }
            waiting_breakout = None
            continue

        if segment is None:
            continue

        side = segment["side"]

        segment["highest_high"] = max(segment["highest_high"], h)
        segment["lowest_low"] = min(segment["lowest_low"], l)
        if green:
            segment["green_count"] += 1
        if red:
            segment["red_count"] += 1
        segment["total_candles"] += 1

        if side == "long":
            segment_move_pct = (segment["highest_high"] - segment["touch_200_price"]) / segment["touch_200_price"] * 100
        else:
            segment_move_pct = (segment["touch_200_price"] - segment["lowest_low"]) / segment["touch_200_price"] * 100
        segment["max_move_pct"] = max(segment["max_move_pct"], segment_move_pct)

        if side == "long":
            ema_structure_ok = ema50 > ema200
            segment_ok = (
                segment["max_move_pct"] >= min_segment_move_pct
                and segment["green_count"] >= min_green_candles
                and ema_structure_ok
            )
        else:
            ema_structure_ok = ema50 < ema200
            segment_ok = (
                segment["max_move_pct"] >= min_segment_move_pct
                and segment["red_count"] >= min_red_candles
                and ema_structure_ok
            )

        # First candle where the segment's move/candle-count/EMA-structure
        # requirement is actually satisfied -- recorded once, not overwritten.
        if segment_ok and segment.get("condition_met_time") is None:
            segment["condition_met_time"] = index

        # Find EMA50 pullback signal candle -- a hammer against the pullback
        # (wrong-colored but a big enough rejection candle) counts too, when enabled
        long_signal_ok = green or is_lower_hammer
        short_signal_ok = red or is_upper_hammer

        if touched_50 and segment_ok and waiting_breakout is None:
            if side == "long" and long_signal_ok:
                waiting_breakout = {
                    "side": "long", "signal_time": index, "signal_high": h,
                    "signal_low": l, "signal_close": c, "segment": segment.copy(),
                    "is_hammer": bool(is_lower_hammer and not green),
                }
            elif side == "short" and short_signal_ok:
                waiting_breakout = {
                    "side": "short", "signal_time": index, "signal_high": h,
                    "signal_low": l, "signal_close": c, "segment": segment.copy(),
                    "is_hammer": bool(is_upper_hammer and not red),
                }
            continue

        # Replace signal candle with a better candle
        if waiting_breakout is not None:
            if side == "long":
                better_long_signal = touched_50 and long_signal_ok and h < waiting_breakout["signal_high"]
                if better_long_signal:
                    waiting_breakout.update({
                        "signal_time": index, "signal_high": h, "signal_low": l,
                        "signal_close": c, "segment": segment.copy(),
                        "is_hammer": bool(is_lower_hammer and not green),
                    })
                    continue
            else:
                better_short_signal = touched_50 and short_signal_ok and l > waiting_breakout["signal_low"]
                if better_short_signal:
                    waiting_breakout.update({
                        "signal_time": index, "signal_high": h, "signal_low": l,
                        "signal_close": c, "segment": segment.copy(),
                        "is_hammer": bool(is_upper_hammer and not red),
                    })
                    continue

        # Entry on breakout
        if waiting_breakout is None:
            continue

        wb = waiting_breakout
        wb_segment = wb["segment"]

        segment_extreme_price = (
            wb_segment["highest_high"] if wb["side"] == "long" else wb_segment["lowest_low"]
        )

        common_trade_data = {
            "Touch_200_Time": wb_segment["touch_200_time"],
            "Touch_200_Price": wb_segment["touch_200_price"],
            "Signal_50_Time": wb["signal_time"],
            "Signal_Is_Hammer": wb.get("is_hammer", False),
            "Entry_Time": index,
            "Segment_Move_%": wb_segment["max_move_pct"],
            "Segment_Extreme_Price": segment_extreme_price,
            "Segment_Condition_Met_Time": wb_segment.get("condition_met_time"),
            "Green_Candles": wb_segment["green_count"],
            "Red_Candles": wb_segment["red_count"],
            "Total_Candles": wb_segment["total_candles"],
            "Previous_1H_High": wb_segment["previous_1h_high"],
            "Previous_1H_Low": wb_segment["previous_1h_low"],
            "Previous_1H_Up_%": wb_segment["previous_1h_up_pct"],
            "Previous_1H_Down_%": wb_segment["previous_1h_down_pct"],
            "Previous_1H_Candles": wb_segment["previous_1h_candles"],
            "Previous_4H_High": wb_segment["previous_4h_high"],
            "Previous_4H_Low": wb_segment["previous_4h_low"],
            "Previous_4H_Up_%": wb_segment["previous_4h_up_pct"],
            "Previous_4H_Down_%": wb_segment["previous_4h_down_pct"],
            "Previous_4H_Candles": wb_segment["previous_4h_candles"],
            "Previous_8H_High": wb_segment["previous_8h_high"],
            "Previous_8H_Low": wb_segment["previous_8h_low"],
            "Previous_8H_Up_%": wb_segment["previous_8h_up_pct"],
            "Previous_8H_Down_%": wb_segment["previous_8h_down_pct"],
            "Previous_8H_Candles": wb_segment["previous_8h_candles"],
            "EMA50_At_Entry": ema50,
            "EMA200_At_Entry": ema200,
        }

        if wb["side"] == "long":
            entry_trigger = wb["signal_high"] + breakout_buffer
            if h > entry_trigger:
                confirmed = (
                    not require_ema_50_5_entry_confirmation
                    or ema_confirms_entry(index, "long", df_5m, "EMA50", "EMA200", ema_50_5_entry_confirmation_window_minutes)
                )
                if confirmed:
                    trades.append({
                        "Side": "Long", **common_trade_data,
                        "Entry_Price": entry_trigger, "SL": wb["signal_low"],
                    })
                    segment = None
                    waiting_breakout = None
                # else: breakout fired but didn't confirm on 5m -- don't take it,
                # keep waiting_breakout active so a later candle can still confirm
        else:
            entry_trigger = wb["signal_low"] - breakout_buffer
            if l < entry_trigger:
                confirmed = (
                    not require_ema_50_5_entry_confirmation
                    or ema_confirms_entry(index, "short", df_5m, "EMA50", "EMA200", ema_50_5_entry_confirmation_window_minutes)
                )
                if confirmed:
                    trades.append({
                        "Side": "Short", **common_trade_data,
                        "Entry_Price": entry_trigger, "SL": wb["signal_high"],
                    })
                    segment = None
                    waiting_breakout = None

    return pd.DataFrame(trades)
