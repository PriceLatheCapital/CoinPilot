"""
Shared bucketing helper used by both the bar-level (evaluation.py) and
trade-level (trade_evaluation.py) tools, so "how do we group trades/bars by
this variable" stays consistent everywhere instead of being reimplemented
per notebook.
"""

from __future__ import annotations

import pandas as pd


def make_groups(series: pd.Series, n_buckets: int = 5):
    """
    Auto-detects whether `series` should be quantile-cut (continuous, enough
    unique values) or grouped by its raw values (categorical, or low-cardinality
    numeric like a boolean flag or an R0..R5 ordinal label). Returns the
    grouping key, aligned to series.index, ready to pass to groupby().
    """
    is_categorical = (
        not pd.api.types.is_numeric_dtype(series)
        or series.nunique() <= n_buckets
    )
    if is_categorical:
        return series
    return pd.qcut(series, n_buckets, duplicates="drop")
