"""
Feature evaluation harness.

Answers, for any variable, before any entry/exit trading logic exists:
  - Does it actually predict forward returns, and how strongly? (information_coefficient / ic_table)
  - Does that hold up over time, or is it a fluke from one period? (chunked_ic_stability)
  - What does the effect actually look like -- monotonic, or just noise? (quantile_returns)
  - Is it just a duplicate of some other variable? (feature_correlation_clusters)
  - Given a pile of features, which ones are worth looking at first? (rank_features)

This is meant to run on a full feature panel (see python_classes/features.py) joined
with forward-return labels (see python_classes/labels.py) -- one row per bar, not
conditioned on any pre-picked "entry" event.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.stats import spearmanr
from scipy.cluster.hierarchy import linkage, fcluster
from scipy.spatial.distance import squareform

from python_classes.binning import make_groups


# ---------------------------------------------------------------------------
# 1. Information Coefficient
# ---------------------------------------------------------------------------

def information_coefficient(feature: pd.Series, label: pd.Series) -> tuple[float, int]:
    """Spearman rank correlation between a feature and a forward-return label. Returns (ic, n)."""
    paired = pd.concat([feature, label], axis=1).dropna()
    if len(paired) < 30:
        return np.nan, len(paired)
    ic, _ = spearmanr(paired.iloc[:, 0], paired.iloc[:, 1])
    return ic, len(paired)


def ic_table(df: pd.DataFrame, feature_cols: list, label_cols: list) -> pd.DataFrame:
    """IC of every numeric feature against every label horizon. The first thing to look at."""
    rows = []
    for feat in feature_cols:
        if not pd.api.types.is_numeric_dtype(df[feat]):
            continue  # categorical features -> use quantile_returns instead
        row = {"feature": feat}
        for label in label_cols:
            ic, n = information_coefficient(df[feat], df[label])
            row[f"ic_{label}"] = ic
            row[f"n_{label}"] = n
        rows.append(row)
    return pd.DataFrame(rows).set_index("feature")


# ---------------------------------------------------------------------------
# 2. Stability across time -- cheap substitute for multiple-testing correction.
#    With 50-300 features tested against one label, some will look "significant"
#    by pure chance. A real effect keeps the same sign across most time chunks;
#    a data-mined one flips around.
# ---------------------------------------------------------------------------

def chunked_ic_stability(
    df: pd.DataFrame, feature_cols: list, label_col: str, n_chunks: int = 6
) -> pd.DataFrame:
    chunk_id = pd.qcut(np.arange(len(df)), n_chunks, labels=False)
    rows = []
    for feat in feature_cols:
        if not pd.api.types.is_numeric_dtype(df[feat]):
            continue
        overall_ic, overall_n = information_coefficient(df[feat], df[label_col])
        chunk_ics = []
        for c in range(n_chunks):
            mask = chunk_id == c
            ic, _ = information_coefficient(df.loc[mask, feat], df.loc[mask, label_col])
            chunk_ics.append(ic)
        chunk_ics = pd.Series(chunk_ics)
        same_sign = int((np.sign(chunk_ics) == np.sign(overall_ic)).sum())
        rows.append({
            "feature": feat,
            "overall_ic": overall_ic,
            "overall_n": overall_n,
            "mean_chunk_ic": chunk_ics.mean(),
            "std_chunk_ic": chunk_ics.std(),
            "chunks_same_sign": same_sign,
            "n_chunks": n_chunks,
            "stability_pct": round(100 * same_sign / n_chunks, 1),
        })
    return pd.DataFrame(rows).set_index("feature")


# ---------------------------------------------------------------------------
# 3. Quantile / group bucket returns -- what the effect actually looks like.
#    Handles both continuous features (auto-bucketed into quantiles) and
#    low-cardinality / categorical ones (grouped by raw value, e.g. session,
#    day_of_week) through the same call.
# ---------------------------------------------------------------------------

def quantile_returns(
    df: pd.DataFrame, feature_col: str, label_col: str, n_buckets: int = 5
) -> pd.DataFrame:
    paired = df[[feature_col, label_col]].dropna()
    groups = make_groups(paired[feature_col], n_buckets)

    summary = paired.groupby(groups, observed=True)[label_col].agg(
        n="count",
        mean="mean",
        median="median",
        win_rate=lambda s: (s > 0).mean() * 100,
    )
    baseline = paired[label_col].mean()
    summary["lift_vs_baseline"] = summary["mean"] - baseline
    return summary


# ---------------------------------------------------------------------------
# 4. Redundancy: correlation clustering across features.
#    Two "different" indicators are often the same underlying effect wearing
#    different clothes (e.g. EMA9>EMA21 and RSI>50 both just measure momentum).
#    Features in the same cluster should count as one vote, not several.
# ---------------------------------------------------------------------------

def feature_correlation_clusters(
    df: pd.DataFrame, feature_cols: list, distance_threshold: float = 0.3
) -> tuple:
    """
    distance_threshold is a cutoff on (1 - |spearman corr|); lower = stricter
    (fewer, purer clusters). 0.3 roughly groups anything with |corr| > 0.7.
    Returns (corr_matrix, clusters_df).
    """
    numeric_cols = [c for c in feature_cols if pd.api.types.is_numeric_dtype(df[c])]
    corr = df[numeric_cols].corr(method="spearman")

    dist = (1 - corr.abs()).fillna(1.0)
    dist_arr = dist.to_numpy(copy=True)
    np.fill_diagonal(dist_arr, 0.0)
    condensed = squareform(dist_arr, checks=False)
    Z = linkage(condensed, method="average")
    cluster_ids = fcluster(Z, t=distance_threshold, criterion="distance")

    clusters = pd.DataFrame({"feature": numeric_cols, "cluster": cluster_ids})
    clusters = clusters.sort_values(["cluster", "feature"]).reset_index(drop=True)
    return corr, clusters


# ---------------------------------------------------------------------------
# 5. Master ranking -- the one-call entry point.
# ---------------------------------------------------------------------------

def rank_features(
    df: pd.DataFrame, feature_cols: list, label_col: str, n_chunks: int = 6
) -> pd.DataFrame:
    """Combines IC + time-stability into one ranked table: what to look at first."""
    ranked = chunked_ic_stability(df, feature_cols, label_col, n_chunks=n_chunks)
    ranked["abs_ic"] = ranked["overall_ic"].abs()
    return ranked.sort_values(["stability_pct", "abs_ic"], ascending=[False, False])
