from pathlib import Path
import pandas as pd
import numpy as np
import pandas_ta as ta


def compare_to_reference(df, df_ref, price_cols=("open", "high", "low", "close"), pct_threshold=0.01, group_gap_minutes=5):
    """
    Compares `df` (primary source) against `df_ref` (an independent reference
    dataset, e.g. a different vendor's 1-minute history) at every overlapping
    timestamp. Flags a bar if ANY price column differs from the reference by
    more than `pct_threshold` (default 1%) -- big enough to skip ordinary
    cross-source timing/spread noise (measured: ~27% of bars differ by >0.1%,
    which is just normal noise, not errors), small enough to catch real bad
    prints (the known 2024-08-08 glitch differs by ~10%).

    This only reports -- nothing in `df` is changed. Use
    apply_reference_correction() afterward, once you've reviewed the list, to
    actually fix specific bars.

    Returns (detail, incidents):
      detail    -- one row per flagged bar: df's value, df_ref's value, and
                   the % difference, for every price column.
      incidents -- flagged bars grouped into contiguous episodes (bars within
                   `group_gap_minutes` of each other merged into one row) --
                   start, end, bar count, worst % difference. Read this
                   first: a sustained multi-minute divergence (e.g. a feed
                   outage) shows as one row here instead of a dozen in
                   `detail`.
    """
    common_idx = df.index.intersection(df_ref.index)
    a = df.loc[common_idx, list(price_cols)]
    b = df_ref.loc[common_idx, list(price_cols)]
    pct_diff = (a - b).abs() / b
    max_diff = pct_diff.max(axis=1)

    flagged_idx = max_diff[max_diff > pct_threshold].index.sort_values()
    if len(flagged_idx) == 0:
        empty_detail = pd.DataFrame(columns=[*price_cols, *(f"{c}_ref" for c in price_cols), "max_pct_diff"])
        empty_incidents = pd.DataFrame(columns=["start", "end", "n_bars", "max_pct_diff"])
        return empty_detail, empty_incidents

    detail = a.loc[flagged_idx].copy()
    for c in price_cols:
        detail[f"{c}_ref"] = b.loc[flagged_idx, c]
    detail["max_pct_diff"] = max_diff.loc[flagged_idx]
    detail = detail.sort_index()

    gap = flagged_idx.to_series().diff() > pd.Timedelta(minutes=group_gap_minutes)
    group_id = gap.cumsum().values
    incidents = (
        detail.assign(_group=group_id)
        .groupby("_group")
        .agg(
            start=("max_pct_diff", lambda s: s.index.min()),
            end=("max_pct_diff", lambda s: s.index.max()),
            n_bars=("max_pct_diff", "size"),
            max_pct_diff=("max_pct_diff", "max"),
        )
        .reset_index(drop=True)
        .sort_values("max_pct_diff", ascending=False)
    )
    return detail, incidents


def apply_reference_correction(df, df_ref, timestamps, price_cols=("open", "high", "low", "close")):
    """
    Replaces df's price columns at the given `timestamps` with df_ref's
    values for those same timestamps. Only touches rows you explicitly pass
    in -- nothing is corrected automatically. Typical use: review
    compare_to_reference()'s `detail`/`incidents` output, pick the timestamps
    (or incident ranges) you actually want fixed, then call this with them.

    Returns a new copy of df -- columns not in `df_ref` (e.g. 'trades',
    'volume') are left untouched.
    """
    out = df.copy()
    timestamps = pd.DatetimeIndex(timestamps).intersection(df_ref.index)
    for c in price_cols:
        if c in df_ref.columns:
            out.loc[timestamps, c] = df_ref.loc[timestamps, c]
    return out


def _detect_bad_ticks(df, window, range_mult, min_wick_pct, min_periods):
    """
    Shared detection logic for clean_bad_ticks / count_bad_ticks -- a within-
    bar wick (body to extreme) big enough, both in % of price and relative to
    the local typical range, that the bar's own open/close don't confirm it.
    See clean_bad_ticks' docstring for why this signature (not a cross-bar
    comparison) is what actually distinguishes a bad tick from a real fast
    move. Returns (bad_low, bad_high) boolean Series aligned to df.index.
    """
    typical_range = (df["high"] - df["low"]).rolling(window, center=True, min_periods=min_periods).median()

    body_low = df[["open", "close"]].min(axis=1)
    body_high = df[["open", "close"]].max(axis=1)

    lower_wick = body_low - df["low"]
    upper_wick = df["high"] - body_high

    has_reference = typical_range.notna() & (typical_range > 0)
    bad_low = has_reference & (lower_wick > range_mult * typical_range) & ((lower_wick / body_low) > min_wick_pct)
    bad_high = has_reference & (upper_wick > range_mult * typical_range) & ((upper_wick / body_high) > min_wick_pct)
    return bad_low, bad_high


def count_bad_ticks(df, window=61, range_mult=8.0, min_wick_pct=0.03, min_periods=15):
    """
    Pass any OHLC dataframe, get back how many bad ticks it has -- same
    detection clean_bad_ticks uses, but report-only, nothing is modified.
    Useful to sanity-check a dataframe on its own (e.g. run this on df3
    before trusting it as the reference in apply_reference_correction --
    a reference source can have its own bad ticks too).

    Returns (n_bad, detail): n_bad is the count; detail is one row per
    flagged bar (its OHLC, which side was flagged, and the wick size as a %
    of price), sorted worst-first.
    """
    bad_low, bad_high = _detect_bad_ticks(df, window, range_mult, min_wick_pct, min_periods)
    is_bad = bad_low | bad_high
    n_bad = int(is_bad.sum())

    body_low = df[["open", "close"]].min(axis=1)
    body_high = df[["open", "close"]].max(axis=1)

    detail = df.loc[is_bad, ["open", "high", "low", "close"]].copy()
    detail["bad_side"] = np.where(bad_low[is_bad], "low", "high")
    detail["wick_pct"] = np.where(
        bad_low[is_bad],
        (body_low[is_bad] - df.loc[is_bad, "low"]) / body_low[is_bad],
        (df.loc[is_bad, "high"] - body_high[is_bad]) / body_high[is_bad],
    )
    detail = detail.sort_values("wick_pct", ascending=False)
    return n_bad, detail


def clean_bad_ticks(df, window=61, range_mult=8.0, min_wick_pct=0.03, min_periods=15):
    """
    Repairs isolated bad-tick wicks -- a high/low the bar's OWN open/close
    don't confirm at all, wildly beyond the bar's real trading (an erroneous
    exchange print). Example: BTCUSD 1m data on 2024-08-08 12:31 has
    open=57587/close=57828.5 but low=51622 -- a 9.7% wick with zero
    continuation, snapping straight back within the same minute. That single
    bad low cascaded into a false EMA200 touch on the 15m chart.

    Deliberately does NOT compare a bar to its neighbors' price level (an
    earlier version of this function did, and it was wrong): a genuine fast
    move -- e.g. BTC's real 2021-01-04 flash crash, ~30,900 to ~28,180 over
    six straight minutes -- looks "anomalous" against a rolling median of
    nearby bars, because that median still reflects pre-move prices. But each
    individual crash candle's own wick (distance from its open/close body out
    to its high/low) stays small -- it closes near where it's trending, it
    doesn't wick out and instantly revert. That's the actual signature of a
    bad tick: a huge wick the same bar's own body does not confirm.

    Flagged only if BOTH:
      1. the wick (body to extreme) is at least `min_wick_pct` of price
         (default 3% -- verified the 2021-01-04 flash crash's worst
         single-minute wick is ~1.4%, well under this, so real crashes
         aren't touched), AND
      2. the wick is at least `range_mult` times the rolling median bar
         range nearby, as an extra cross-check across volatility regimes.

    Only the bar's own open/close bounds are used as the replacement (the
    wick is removed, the real body is untouched).

    Call this on the raw 1-minute dataframe, before resampling to 5m/15m --
    a bad 1-minute tick otherwise corrupts every higher timeframe it rolls
    into. Returns a copy with 'high'/'low' repaired and an 'is_repaired_tick'
    flag column added; no other columns are changed.
    """
    out = df.copy()
    bad_low, bad_high = _detect_bad_ticks(df, window, range_mult, min_wick_pct, min_periods)

    body_low = out[["open", "close"]].min(axis=1)
    body_high = out[["open", "close"]].max(axis=1)

    out.loc[bad_low, "low"] = body_low[bad_low]
    out.loc[bad_high, "high"] = body_high[bad_high]

    out["is_repaired_tick"] = bad_low | bad_high
    return out


def get_session_vectorized(hours):
    """
    Existing session tagger, moved here (unchanged) from the strategy notebooks
    so it can be imported instead of re-pasted in every notebook.
    """
    return np.select(
        [
            (hours >= 0) & (hours < 8),
            (hours >= 8) & (hours < 9),
            (hours >= 9) & (hours < 13),
            (hours >= 13) & (hours < 17),
            (hours >= 17) & (hours < 24),
        ],
        [
            'Asia',
            'Asia_London',
            'London',
            'London_Newyork',
            'Newyork'
        ],
        default='Unknown'
    )


def add_elephant_edge_levels(
    df: pd.DataFrame,
    session: str = "0000-2345",          # kept for compatibility; midnight session assumed here
    lookback: int = 20,
    levels_csv: str = "25,35,63,74,85",
    range_mode: str = "Median",          # "Median" or "Mean"
    min_history: int = 10,               # same condition you used
    date_col_name: str = "date",
) -> pd.DataFrame:
    """
    Adds Elephant Edge levels to every row of df.

    Assumptions (matching your current code):
    - A "session" = one calendar day (df.index normalized to date).
    - sess_open is the first bar open of the day.
    - sess_high/low are day max/min.
    - base_range is median/mean of last `lookback` session ranges, only after `min_history` ranges exist.
    """
    out = df.copy()

    # Parse levels
    levels = [float(l.strip()) for l in levels_csv.split(",") if l.strip()]
    range_mode = range_mode.capitalize()
    if range_mode not in ("Median", "Mean"):
        raise ValueError("range_mode must be 'Median' or 'Mean'")

    # Session key (midnight boundary)
    out[date_col_name] = out.index.date

    session_data = []
    ranges = []

    for sess_date, group in out.groupby(date_col_name, sort=True):
        if group.empty:
            continue

        sess_open = group["open"].iloc[0]
        sess_high = group["high"].max()
        sess_low  = group["low"].min()

        sess_range = sess_high - sess_low
        ranges.append(sess_range)

        if len(ranges) > lookback:
            ranges.pop(0)

        if len(ranges) >= min_history:
            base_range = float(np.median(ranges) if range_mode == "Median" else np.mean(ranges))
        else:
            base_range = 0.0

        level_dict = {
            date_col_name: sess_date,
            "sess_open": sess_open,
            "sess_high": sess_high,
            "sess_low": sess_low,
            "sess_range": sess_range,
            "base_range": base_range,
            "num_ranges_used": len(ranges),
        }

        for lvl in levels:
            frac = lvl / 100.0
            # keep your exact column naming style
            level_dict[f"up_{lvl}%"] = sess_open + base_range * frac
            level_dict[f"dn_{lvl}%"] = sess_open - base_range * frac

        session_data.append(level_dict)

    session_df = pd.DataFrame(session_data).set_index(date_col_name)

    # Join levels back to every bar
    out = out.join(session_df, on=date_col_name)

    # Optional: drop helper date column if you don't want it
    # out = out.drop(columns=[date_col_name])

    return out