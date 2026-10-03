"""
Context variables attached to an existing trades_df (e.g. from
strategies.generate_ema200_ema50_segment_trades). Each function takes
trades_df plus some supporting price data and returns trades_df with new
columns added -- small and independently checkable, same philosophy as
features.py.

NAMING CONVENTION -- every new column follows this so names stay predictable
and greppable instead of one-off:

  Timeline points on the trade (short stems, always the same meaning):
    seg_touch   = Touch_200_Time   (the EMA200(15m) touch that starts the segment)
    seg_cond    = Segment_Condition_Met_Time (move %/candle-count/structure satisfied)
    seg_signal  = Signal_50_Time   (the EMA50(15m) pullback candle)
    seg_entry   = Entry_Time       (breakout entry)

  Indicators:
    ema_cross_15 = the 50/200 EMA cross, on the 15m chart (same timeframe as seg_touch)
    ema_200_5    = EMA200 on the 5m chart

  Column prefixes:
    time_...     = a timestamp
    dir_...      = a direction ('bull'/'bear')
    diff_mins_<A>_to_<B> = minutes between timeline point/event A and B
    is_...       = a boolean
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from python_classes.strategies import ema_confirms_entry


# ---------------------------------------------------------------------------
# 1. 50/200 EMA crossover timing, on the SAME timeframe as the EMA200 touch
#    (15m) -- when did the trend last actually flip, relative to the touch
#    that started this segment.
# ---------------------------------------------------------------------------

def add_ema_cross_events(df: pd.DataFrame, fast_col: str = "EMA50", slow_col: str = "EMA200") -> pd.DataFrame:
    """Flags every bar where `fast_col` crosses `slow_col`, with the direction."""
    out = df.copy()
    diff_sign = np.sign(out[fast_col] - out[slow_col])
    cross_up = (diff_sign > 0) & (diff_sign.shift(1) <= 0)
    cross_down = (diff_sign < 0) & (diff_sign.shift(1) >= 0)
    out["cross_dir"] = np.select([cross_up, cross_down], ["bull", "bear"], default=None)
    return out


def attach_crossover_lag(
    trades_df: pd.DataFrame,
    df_15m_with_cross: pd.DataFrame,
    touch_col: str = "Touch_200_Time",
    entry_col: str = "Entry_Time",
) -> pd.DataFrame:
    """
    For each trade: the most recent 15m EMA50/EMA200 cross at-or-before the
    EMA200 touch (how long ago, and which direction), and the next one after
    the touch *if it happens before entry* (does confirmation lag the touch
    signal instead of leading it). `df_15m_with_cross` should be the same 15m
    dataframe the touch itself was detected on (output of add_ema_cross_events).

    Adds:
      ema_cross_15_dir_before_touch, ema_cross_15_time_before_touch,
      diff_mins_before_touch_ema_cross_15   -- most recent cross at/before the touch
      ema_cross_15_dir_after_touch, ema_cross_15_time_after_touch,
      diff_mins_after_touch_ema_cross_15    -- next cross after touch (only if before entry)
      ema_cross_15_before_confirms_side     -- did the BEFORE cross already agree with Side
      ema_cross_15_after_confirms_side      -- did the AFTER cross (if any) agree with Side
    """
    events = df_15m_with_cross.loc[df_15m_with_cross["cross_dir"].notna(), ["cross_dir"]].copy()
    events["cross_time"] = events.index
    events = events.reset_index(drop=True)

    # Work with a clean 0..n-1 index throughout so Series assignment aligns by
    # position (not by the original trade index) and tz-aware dtypes survive --
    # `.values`/`.to_numpy()` on a tz-aware column silently drops the tz, which
    # then breaks the datetime subtraction below.
    sorted_original_index = trades_df.sort_values(touch_col).index
    out = trades_df.sort_values(touch_col).reset_index(drop=True).copy()

    before = pd.merge_asof(
        out[[touch_col]], events, left_on=touch_col, right_on="cross_time", direction="backward"
    )
    after = pd.merge_asof(
        out[[touch_col]], events, left_on=touch_col, right_on="cross_time", direction="forward"
    )

    out["ema_cross_15_dir_before_touch"] = before["cross_dir"]
    out["ema_cross_15_time_before_touch"] = before["cross_time"]
    out["diff_mins_before_touch_ema_cross_15"] = (
        (out[touch_col] - out["ema_cross_15_time_before_touch"]).dt.total_seconds() / 60
    )

    out["ema_cross_15_dir_after_touch"] = after["cross_dir"]
    out["ema_cross_15_time_after_touch"] = after["cross_time"]
    out["diff_mins_after_touch_ema_cross_15"] = (
        (out["ema_cross_15_time_after_touch"] - out[touch_col]).dt.total_seconds() / 60
    )

    # only keep the "after" cross if it actually happened before entry --
    # otherwise it's just some unrelated future cross, not a confirmation of this segment
    happened_before_entry = out["ema_cross_15_time_after_touch"] <= out[entry_col]
    after_cols = ["ema_cross_15_dir_after_touch", "ema_cross_15_time_after_touch", "diff_mins_after_touch_ema_cross_15"]
    out.loc[~happened_before_entry, after_cols] = np.nan

    side_expected_dir = np.where(out["Side"].str.lower() == "long", "bull", "bear")
    out["ema_cross_15_before_confirms_side"] = out["ema_cross_15_dir_before_touch"] == side_expected_dir
    out["ema_cross_15_after_confirms_side"] = out["ema_cross_15_dir_after_touch"] == side_expected_dir

    out.index = sorted_original_index
    return out.sort_index()


# ---------------------------------------------------------------------------
# 2. Does price touch EMA200 on the 5-minute chart at any point during the
#    pullback wait -- from the EMA50(15m) signal candle up to actual entry
#    (entry can land more than one 15m candle after the signal, since the
#    strategy keeps waiting for a better pullback candle / the breakout).
# ---------------------------------------------------------------------------

def attach_pullback_touches_fast_ema200(
    trades_df: pd.DataFrame,
    df_fast: pd.DataFrame,
    signal_col: str = "Signal_50_Time",
    entry_col: str = "Entry_Time",
    ema200_col: str = "EMA200",
) -> pd.DataFrame:
    """
    From the pullback signal candle through to entry (inclusive), checks every
    fast-timeframe (e.g. 5m) bar in that window for an EMA200 touch
    (high >= EMA200 >= low) at any point.

    Adds: is_ema_200_5_touched_during_pullback
    """
    out = trades_df.copy()
    touches = []
    for signal_time, entry_time in zip(out[signal_col], out[entry_col]):
        if pd.isna(signal_time) or pd.isna(entry_time):
            touches.append(False)
            continue
        window = df_fast.loc[signal_time:entry_time]
        if window.empty:
            touches.append(False)
            continue
        touched = ((window["high"] >= window[ema200_col]) & (window["low"] <= window[ema200_col])).any()
        touches.append(bool(touched))
    out["is_ema_200_5_touched_during_pullback"] = touches
    return out


# ---------------------------------------------------------------------------
# 2b. General-purpose version of the above: the actual TIMESTAMP (and PRICE)
#     of the first touch of ANY EMA, on ANY fast-timeframe dataframe, searching
#     forward from any starting point on the trade (seg_touch, seg_cond, ...).
#     The starting bar itself is always excluded, so the result is guaranteed
#     strictly AFTER `start_col`. A building-block -- once you have the touch
#     time/price, you can derive "did it happen before/after the pullback
#     signal", "how much did price move from there to entry", etc. without
#     re-scanning price data each time.
# ---------------------------------------------------------------------------

def attach_first_ema_fast_touch(
    trades_df: pd.DataFrame,
    df_fast: pd.DataFrame,
    start_col: str,
    time_col: str,
    minutes_col: str,
    price_col: str,
    ema_col: str = "EMA200",
    max_lookahead_hours: float = 48,
) -> pd.DataFrame:
    """
    For each trade: the timestamp AND price (close of that bar) of the first
    fast-timeframe (e.g. 5m) bar STRICTLY AFTER `start_col` where price
    touches `ema_col` on that timeframe (high >= ema_col >= low). NaT/NaN if
    none found within max_lookahead_hours (or if `start_col` itself is NaT).

    `time_col`/`minutes_col`/`price_col` are required (not defaulted) since
    this same function gets called repeatedly with different `ema_col` /
    `start_col` combinations -- e.g.:
      ema_col='EMA200', start_col='Touch_200_Time'             -> ema_200_5 from seg_touch
      ema_col='EMA200', start_col='Segment_Condition_Met_Time' -> ema_200_5 from seg_cond
      ema_col='EMA50',  start_col='Segment_Condition_Met_Time' -> ema_50_5 from seg_cond
    Name the output columns to match (see NAMING CONVENTION above) so it's
    clear which combination produced them.
    """
    out = trades_df.copy()
    touch_times = []
    touch_prices = []
    for start_time in out[start_col]:
        if pd.isna(start_time):
            touch_times.append(pd.NaT)
            touch_prices.append(np.nan)
            continue
        window = df_fast.loc[start_time: start_time + pd.Timedelta(hours=max_lookahead_hours)]
        if not window.empty and window.index[0] == start_time:
            window = window.iloc[1:]  # exclude the starting bar -- must be strictly after
        if window.empty:
            touch_times.append(pd.NaT)
            touch_prices.append(np.nan)
            continue
        touched = window.loc[(window["high"] >= window[ema_col]) & (window["low"] <= window[ema_col])]
        if touched.empty:
            touch_times.append(pd.NaT)
            touch_prices.append(np.nan)
        else:
            touch_times.append(touched.index[0])
            touch_prices.append(touched["close"].iloc[0])

    out[time_col] = pd.Series(touch_times, index=out.index)
    out[price_col] = pd.Series(touch_prices, index=out.index)
    out[minutes_col] = (out[time_col] - out[start_col]).dt.total_seconds() / 60
    return out


def nan_touch_after_entry(
    trades_df: pd.DataFrame,
    time_col: str,
    other_cols: list = None,
    entry_col: str = "Entry_Time",
) -> pd.DataFrame:
    """
    NaNs out `time_col` (and any listed `other_cols` derived from it, e.g. its
    price/minutes columns) wherever the touch landed AFTER entry already
    happened. A touch found "sometime in the next 48h" isn't meaningful as a
    "before entry" reference point once entry has already triggered --
    without this, pct_move_to_entry / extreme-price-between calculations
    built on top of it end up comparing against a window that already ended.
    """
    out = trades_df.copy()
    after_entry = out[time_col] > out[entry_col]
    for c in [time_col] + (other_cols or []):
        out.loc[after_entry, c] = pd.NaT if pd.api.types.is_datetime64_any_dtype(out[c]) else np.nan
    return out


def attach_ema_fast_touch_relative_flags(
    trades_df: pd.DataFrame,
    touch_time_col: str,
    before_signal_col: str,
    before_entry_col: str,
    to_signal_col: str,
    to_entry_col: str,
    signal_col: str = "Signal_50_Time",
    entry_col: str = "Entry_Time",
) -> pd.DataFrame:
    """
    Relates an attach_first_ema_fast_touch timestamp to the rest of the
    trade's timeline -- did it happen before the pullback signal, before
    entry, and how many minutes from each. Output column names are required
    (not defaulted) for the same reason as attach_first_ema_fast_touch.
    """
    out = trades_df.copy()
    t = out[touch_time_col]
    out[before_signal_col] = t <= out[signal_col]
    out[before_entry_col] = t <= out[entry_col]
    out[to_signal_col] = (out[signal_col] - t).dt.total_seconds() / 60
    out[to_entry_col] = (out[entry_col] - t).dt.total_seconds() / 60
    return out


# ---------------------------------------------------------------------------
# 2c. How much price moves, in the trade's favor, from some reference price
#     (e.g. the EMA50(5m) touch price above) to actual entry. Answers "if I'd
#     marked my level here, how much of the eventual move was already
#     captured by the time entry triggers".
# ---------------------------------------------------------------------------

def attach_pct_move_to_entry(
    trades_df: pd.DataFrame,
    from_price_col: str,
    output_col: str,
    entry_price_col: str = "Entry_Price",
    side_col: str = "Side",
) -> pd.DataFrame:
    """
    Direction-adjusted % move from `from_price_col` to Entry_Price. Positive =
    price moved further in the trade's favor between that reference price and
    actual entry (e.g. for a Short, price falling further).
    """
    out = trades_df.copy()
    is_long = out[side_col].str.lower() == "long"
    from_price = out[from_price_col]
    entry_price = out[entry_price_col]
    long_move = (entry_price - from_price) / from_price * 100
    short_move = (from_price - entry_price) / from_price * 100
    out[output_col] = np.where(is_long, long_move, short_move)
    return out


# ---------------------------------------------------------------------------
# 2d. The extreme price (high for Long, low for Short) reached between two
#     points on the trade's timeline -- e.g. between the EMA50(5m) touch and
#     entry. pct_move_to_entry above only compares the two endpoints; this
#     catches whether price pushed further in the trade's favor at some point
#     in between before pulling back to actually trigger entry.
# ---------------------------------------------------------------------------

def attach_extreme_price_between(
    trades_df: pd.DataFrame,
    df_price: pd.DataFrame,
    start_col: str,
    end_col: str,
    output_col: str,
    side_col: str = "Side",
    end_offset: pd.Timedelta = pd.Timedelta(0),
    require_start_before_end: bool = True,
) -> pd.DataFrame:
    """
    Highest high (Long) / lowest low (Short) in `df_price` between `start_col`
    and `end_col` (inclusive). Use fine-grained data (e.g. 1m) for `df_price`
    so the extreme isn't blurred by wider bars.

    `end_offset`: `end_col` is often a bar's left-labeled start, not the exact
    moment something happened inside that bar -- e.g. Entry_Time is the start
    of the 15m candle the breakout triggered in, so the actual trigger price
    can be touched anywhere in the following ~14 minutes. Pass
    `pd.Timedelta(minutes=14)` when `end_col` is a 15m timestamp and
    `df_price` is 1m, so the window covers the whole entry candle instead of
    stopping at its first minute.

    `require_start_before_end`: if True (default), rows where `start_col` is
    already after `end_col` -- e.g. the EMA touch this is chained from landed
    after entry already happened -- get NaN instead of a nonsensical
    zero/negative-length window.
    """
    out = trades_df.copy()
    extremes = []
    for start_time, end_time, side in zip(out[start_col], out[end_col], out[side_col]):
        if pd.isna(start_time) or pd.isna(end_time):
            extremes.append(np.nan)
            continue
        if require_start_before_end and start_time > end_time:
            extremes.append(np.nan)
            continue
        window = df_price.loc[start_time: end_time + end_offset]
        if window.empty:
            extremes.append(np.nan)
            continue
        extremes.append(window["high"].max() if side.lower() == "long" else window["low"].min())
    out[output_col] = extremes
    return out


# ---------------------------------------------------------------------------
# 3. How far the segment's move traveled through the existing Elephant Edge
#    up_/dn_ levels (R1..R5, ascending). Requires Segment_Extreme_Price
#    (see strategies.generate_ema200_ema50_segment_trades).
# ---------------------------------------------------------------------------

DEFAULT_LEVEL_TO_R = {25.0: "R1", 35.0: "R2", 63.0: "R3", 74.0: "R4", 85.0: "R5"}


def attach_furthest_level_reached(
    trades_df: pd.DataFrame,
    df_with_levels: pd.DataFrame,
    touch_col: str = "Touch_200_Time",
    extreme_col: str = "Segment_Extreme_Price",
    level_to_r: dict = None,
) -> pd.DataFrame:
    """
    Uses the existing Elephant Edge up_/dn_ levels (add_elephant_edge_levels,
    constant per day) to find the furthest R-level the segment's extreme
    reached, relative to the levels in force on the touch day. 'R0' = didn't
    reach even the first level.

    Adds: furthest_level_reached
    """
    level_to_r = level_to_r or DEFAULT_LEVEL_TO_R
    ordered = sorted(level_to_r.items())  # ascending by level

    levels_at_touch = df_with_levels.reindex(trades_df[touch_col]).reset_index(drop=True)
    out = trades_df.reset_index(drop=True).copy()

    furthest = []
    for i, row in out.iterrows():
        side = row["Side"].lower()
        extreme = row[extreme_col]
        lvl_row = levels_at_touch.iloc[i]

        reached = "R0"
        for level, r_name in ordered:
            col = f"up_{level}%" if side == "long" else f"dn_{level}%"
            level_val = lvl_row.get(col, np.nan)
            if pd.isna(level_val):
                continue
            hit = (extreme >= level_val) if side == "long" else (extreme <= level_val)
            if hit:
                reached = r_name
        furthest.append(reached)

    out["furthest_level_reached"] = furthest
    out.index = trades_df.index
    return out


# ---------------------------------------------------------------------------
# 4. EMA values (any timeframe) at a given point on the trade's timeline, plus
#    whether the fast/slow stack agrees with the trade's side at that point --
#    e.g. EMA50(5m)/EMA200(5m) at Entry_Time: Long wants EMA50 > EMA200,
#    Short wants EMA50 < EMA200.
# ---------------------------------------------------------------------------

def attach_ema_values_at_time(
    trades_df: pd.DataFrame,
    df_fast: pd.DataFrame,
    at_col: str,
    ema_cols: dict,
) -> pd.DataFrame:
    """
    Looks up EMA values from `df_fast` at the bar at-or-before `at_col` for
    every trade (asof lookup -- no lookahead).

    `ema_cols`: {source column in df_fast -> output column name}, e.g.
      {'EMA50': 'ema_50_5_at_seg_entry', 'EMA200': 'ema_200_5_at_seg_entry'}
    """
    sorted_original_index = trades_df.sort_values(at_col).index
    out = trades_df.sort_values(at_col).reset_index(drop=True).copy()

    src = df_fast[list(ema_cols.keys())].copy()
    src[at_col] = src.index
    src = src.reset_index(drop=True)

    merged = pd.merge_asof(out[[at_col]], src, on=at_col, direction="backward")
    for src_col, out_col in ema_cols.items():
        out[out_col] = merged[src_col].values

    out.index = sorted_original_index
    return out.sort_index()


def attach_ema_stack_favors_side(
    trades_df: pd.DataFrame,
    fast_col: str,
    slow_col: str,
    output_col: str,
    side_col: str = "Side",
) -> pd.DataFrame:
    """
    True if the fast/slow EMA stack agrees with the trade's side: Long wants
    fast_col > slow_col, Short wants fast_col < slow_col.
    """
    out = trades_df.copy()
    is_long = out[side_col].str.lower() == "long"
    out[output_col] = np.where(is_long, out[fast_col] > out[slow_col], out[fast_col] < out[slow_col])
    return out


# ---------------------------------------------------------------------------
# 5. Extra entry-quality filter: does the breakout actually confirm on the
#    5-minute chart, or does it land in the ambiguous zone between EMA50(5m)
#    and EMA200(5m) -- which can bounce back up to EMA200(5m) (risking the
#    stop) before reversing back in the trade's favor.
# ---------------------------------------------------------------------------

def attach_ema_50_5_entry_confirmation(
    trades_df: pd.DataFrame,
    df_fast: pd.DataFrame,
    entry_col: str = "Entry_Time",
    fast_ema_col: str = "EMA50",
    slow_ema_col: str = "EMA200",
    entry_window_minutes: float = 14,
    output_col: str = "is_ema_50_5_entry_confirmed",
) -> pd.DataFrame:
    """
    Scans the fast-timeframe (e.g. 5m) bars across the entry candle's full
    window (`entry_col` to `entry_col` + `entry_window_minutes` -- 14 default,
    since Entry_Time is normally a 15m left-labeled timestamp) for any of:
      - a close beyond `fast_ema_col` in the trade's direction (clean confirmation), OR
      - a touch of `slow_ema_col` at any point (price already reached the
        deeper level, so an ambiguous bounce back to it is less of a surprise), OR
      - a close at/beyond `slow_ema_col`, colored in the trade's direction.
    True if any of these hold. False means the entry candle closed in the
    ambiguous zone between the two EMAs without ever reaching either boundary
    convincingly -- the case that can bounce back to EMA200(5m) and tag the
    stop before reversing in the trade's favor.
    """
    out = trades_df.copy()
    confirmed = [
        False if pd.isna(entry_time) else ema_confirms_entry(
            entry_time, side.lower(), df_fast, fast_ema_col, slow_ema_col, entry_window_minutes
        )
        for entry_time, side in zip(out[entry_col], out["Side"])
    ]
    out[output_col] = confirmed
    return out


# ---------------------------------------------------------------------------
# 6. Alternative stop-loss: placed just beyond EMA200(5m) instead of the
#    signal candle's opposite extreme -- gives room to tolerate a touch of
#    EMA200(5m) (consistent with attach_ema_50_5_entry_confirmation treating
#    a touch as fine) while still stopping out if price breaks meaningfully
#    past it.
# ---------------------------------------------------------------------------

def attach_ema200_5_stop_loss(
    trades_df: pd.DataFrame,
    ema200_col: str = "ema_200_5_at_seg_entry",
    entry_price_col: str = "Entry_Price",
    buffer_pct: float = 0.0006,
    side_col: str = "Side",
    output_col: str = "SL_ema200_5",
) -> pd.DataFrame:
    """
    New candidate SL: `buffer_pct` beyond EMA200(5m) at entry (default 0.06%,
    the midpoint of the 0.04%-0.08% range) -- below EMA200(5m) for Long,
    above it for Short. Requires `ema200_col` already on trades_df (e.g. via
    attach_ema_values_at_time(..., ema_cols={'EMA200': 'ema_200_5_at_seg_entry'})).

    Edge case: if EMA200(5m) is already past Entry_Price at entry (rare --
    verified ~0.3% of trades), the EMA-based level would land on the wrong
    side of entry (a positive-risk SL, i.e. invalid). Falls back to
    `buffer_pct` off Entry_Price directly for those rows instead.

    This only adds the column -- it doesn't touch the strategy's own `SL`.
    Compare the two directly (e.g. distance from Entry_Price, or feed each
    into a stop-aware outcome function) before deciding which to actually use.
    """
    out = trades_df.copy()
    is_long = out[side_col].str.lower() == "long"
    ema200 = out[ema200_col]
    entry_price = out[entry_price_col]

    candidate = np.where(is_long, ema200 * (1 - buffer_pct), ema200 * (1 + buffer_pct))
    fallback = np.where(is_long, entry_price * (1 - buffer_pct), entry_price * (1 + buffer_pct))
    invalid = np.where(is_long, candidate >= entry_price, candidate <= entry_price)

    out[output_col] = np.where(invalid, fallback, candidate)
    out[f"{output_col}_used_fallback"] = invalid
    return out
