"""Make anything the API returns JSON-safe: NaN/inf -> None, numpy scalars ->
Python, Timestamps/dates -> ISO strings. Applied to every response."""

import datetime as dt
import math

import numpy as np
import pandas as pd


def clean(o):
    if o is None or isinstance(o, (bool, str)):
        return o
    if isinstance(o, dict):
        return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple, set)):
        return [clean(v) for v in o]
    if isinstance(o, pd.DataFrame):
        return clean(o.to_dict(orient="records"))
    if isinstance(o, pd.Series):
        return clean(o.to_dict())
    if isinstance(o, (pd.Timestamp, dt.datetime, dt.date, dt.time)):
        return None if pd.isna(o) else o.isoformat()
    if isinstance(o, np.generic):
        o = o.item()
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, int):
        return o
    try:
        if pd.isna(o):
            return None
    except (TypeError, ValueError):
        pass
    return str(o)
