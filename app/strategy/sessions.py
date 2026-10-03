import numpy as np
import pandas as pd


SESSION_ORDER = [
    "Asia",
    "Asia_London",
    "London",
    "London_Newyork",
    "Newyork",
]


def session_for_hour(hour: int) -> str:
    if 0 <= hour < 8:
        return "Asia"
    if 8 <= hour < 9:
        return "Asia_London"
    if 9 <= hour < 13:
        return "London"
    if 13 <= hour < 17:
        return "London_Newyork"
    if 17 <= hour < 24:
        return "Newyork"
    return "Unknown"


def add_session_column(df: pd.DataFrame) -> pd.DataFrame:
    result = df.copy()
    hours = result.index.hour
    result["session_belong"] = np.select(
        [
            (hours >= 0) & (hours < 8),
            (hours >= 8) & (hours < 9),
            (hours >= 9) & (hours < 13),
            (hours >= 13) & (hours < 17),
            (hours >= 17) & (hours < 24),
        ],
        SESSION_ORDER,
        default="Unknown",
    )
    return result
