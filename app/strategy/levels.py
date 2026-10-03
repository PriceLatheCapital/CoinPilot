import numpy as np
import pandas as pd


LEVEL_MAP = {
    "R1": 25.0,
    "R2": 35.0,
    "R3": 63.0,
    "R4": 74.0,
    "R5": 85.0,
}


# def add_daily_levels(
#     df: pd.DataFrame,
#     lookback: int = 20,
#     min_history: int = 10,
#     range_mode: str = "Median",
# ) -> pd.DataFrame:
#     result = df.copy()
#     result["date"] = result.index.date

#     mode = range_mode.strip().lower()
#     if mode not in {"median", "mean"}:
#         raise ValueError("range_mode must be Median or Mean")

#     rows = []
#     rolling_ranges: list[float] = []

#     for date_value, group in result.groupby("date", sort=True):
#         session_open = float(group["open"].iloc[0])
#         session_high = float(group["high"].max())
#         session_low = float(group["low"].min())
#         session_range = session_high - session_low

#         rolling_ranges.append(session_range)
#         if len(rolling_ranges) > lookback:
#             rolling_ranges.pop(0)

#         if len(rolling_ranges) >= min_history:
#             base_range = float(
#                 np.median(rolling_ranges)
#                 if mode == "median"
#                 else np.mean(rolling_ranges)
#             )
#         else:
#             base_range = 0.0

#         row = {
#             "date": date_value,
#             "sess_open": session_open,
#             "sess_high": session_high,
#             "sess_low": session_low,
#             "sess_range": session_range,
#             "base_range": base_range,
#             "num_ranges_used": len(rolling_ranges),
#         }

#         for name, percent in LEVEL_MAP.items():
#             distance = base_range * (percent / 100.0)
#             row[f"{name}_up"] = session_open + distance
#             row[f"{name}_down"] = session_open - distance

#         rows.append(row)

#     levels = pd.DataFrame(rows).set_index("date")
#     return result.join(levels, on="date")


def latest_daily_level_snapshot(df: pd.DataFrame) -> dict:
    if df.empty:
        raise ValueError("Cannot build levels from an empty DataFrame")

    row = df.iloc[-1]
    snapshot = {
        "date": str(row["date"]),
        "session_open": float(row["sess_open"]),
        "base_range": float(row["base_range"]),
        "ranges_used": int(row["num_ranges_used"]),
    }

    for level in LEVEL_MAP:
        snapshot[f"{level}_up"] = float(row[f"{level}_up"])
        snapshot[f"{level}_down"] = float(row[f"{level}_down"])
    return snapshot



def add_daily_levels(
    df: pd.DataFrame,
    session: str = "0000-2345",          # kept for compatibility; midnight session assumed here
    lookback: int = 60,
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

        # for lvl in levels:
        #     frac = lvl / 100.0
        #     # keep your exact column naming style
        #     level_dict[f"up_{lvl}%"] = sess_open + base_range * frac
        #     level_dict[f"dn_{lvl}%"] = sess_open - base_range * frac
        for name, percent in LEVEL_MAP.items():
            frac = percent / 100.0
            #distance = base_range * (percent / 100.0)
            level_dict[f"{name}_up"] = sess_open + base_range * frac
            level_dict[f"{name}_down"] = sess_open - base_range * frac

        session_data.append(level_dict)

    session_df = pd.DataFrame(session_data).set_index(date_col_name)

    # Join levels back to every bar
    out = out.join(session_df, on=date_col_name)

    # Optional: drop helper date column if you don't want it
    # out = out.drop(columns=[date_col_name])

    return out