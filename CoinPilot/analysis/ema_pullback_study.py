"""Quick vectorised study of the 1m EMA50 / EMA200 pullback idea (research only).

Trend = 1m EMA50 above EMA200 (long) / below (short). Signal on a closed 1m bar
that touches the chosen EMA (within tol points) after `fresh` bars clear of it,
and closes back on the trend side. Entry at that close, stop beyond the EMA /
the bar's extreme (+buffer), clamped to sl_min..sl_max (skip if wider), target
R x risk. Same pessimistic rules as the backtester: stop first if a bar hits both,
slippage 0.02% per side, taker 0.05% + 18% GST per side.

This is only for sweeping parameters fast; numbers that matter come from the
real engine (strategies/ema_pullback via shared.runner.backtest).

    python -m analysis.ema_pullback_study
"""

import itertools

import numpy as np
import pandas as pd

from shared.data_fetcher.candle_pipeline import CandlePipeline
from shared.data_fetcher.history_loader import load_one_minute
from shared.indicators.ema import add_emas

SLIP, FEE = 0.0002, 0.0005 * 1.18
COST_FRAC = 2 * SLIP + 2 * FEE          # round trip, as a fraction of price
MAX_HOLD = 24 * 60                      # minutes; force exit at close after this


def _ema(x, n):
    return pd.Series(x).ewm(span=n, adjust=False, min_periods=n).mean().to_numpy()


def prepare(one):
    o, h, l, c = (one[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    d = {"idx": one.index, "o": o, "h": h, "l": l, "c": c, "e50": _ema(c, 50), "e200": _ema(c, 200)}
    five = add_emas(CandlePipeline._closed_resample(one, "5min", one.index.max() + pd.Timedelta(minutes=1)))
    five.index = five.index + pd.Timedelta(minutes=5)             # close time
    f = five[["close", "EMA50", "EMA200"]].reindex(one.index + pd.Timedelta(minutes=1), method="ffill")
    d["f5_up"] = ((f["close"] > f["EMA50"]) & (f["EMA50"] > f["EMA200"])).to_numpy()
    d["f5_dn"] = ((f["close"] < f["EMA50"]) & (f["EMA50"] < f["EMA200"])).to_numpy()
    return d


def signals(d, level="EMA50", tol=5.0, fresh=10, min_gap=0.0, filter5=False):
    h, l, c, e50, e200 = d["h"], d["l"], d["c"], d["e50"], d["e200"]
    L = e50 if level == "EMA50" else e200
    up = (e50 > e200 + min_gap)
    dn = (e50 < e200 - min_gap)
    # fresh: the previous `fresh` bars stayed clear of the level
    clear_above = pd.Series(l - L > tol).rolling(fresh).min().shift(1).fillna(0).to_numpy().astype(bool)
    clear_below = pd.Series(L - h > tol).rolling(fresh).min().shift(1).fillna(0).to_numpy().astype(bool)
    long_ = up & clear_above & (l <= L + tol) & (c > L)
    short = dn & clear_below & (h >= L - tol) & (c < L)
    if filter5:
        long_ &= d["f5_up"]
        short &= d["f5_dn"]
    return long_, short, L


def simulate(d, long_, short, L, buffer=10.0, sl_min=50.0, sl_max=300.0, rr=2.0):
    h, l, c, idx = d["h"], d["l"], d["c"], d["idx"]
    n = len(c)
    rows, busy_until = [], -1
    for i in np.flatnonzero(long_ | short):
        if i <= busy_until or i + 1 >= n:
            continue
        side = 1 if long_[i] else -1
        entry = c[i]
        stop = (min(l[i], L[i]) - buffer) if side == 1 else (max(h[i], L[i]) + buffer)
        risk = abs(entry - stop)
        if risk > sl_max:
            continue
        risk = max(risk, sl_min)
        stop, tp = entry - side * risk, entry + side * rr * risk
        j_end = min(n, i + 1 + MAX_HOLD)
        hh, ll = h[i + 1:j_end], l[i + 1:j_end]
        hit_sl = np.flatnonzero(ll <= stop) if side == 1 else np.flatnonzero(hh >= stop)
        hit_tp = np.flatnonzero(hh >= tp) if side == 1 else np.flatnonzero(ll <= tp)
        a = hit_sl[0] if len(hit_sl) else 10**9
        b = hit_tp[0] if len(hit_tp) else 10**9
        if a == b == 10**9:
            k, px, why = j_end - 1 - (i + 1), c[j_end - 1], "time"
        elif a <= b:
            k, px, why = a, stop, "stop"
        else:
            k, px, why = b, tp, "target"
        gross = side * (px - entry)
        cost = COST_FRAC * entry
        rows.append((idx[i], side, entry, risk, gross, gross - cost, why, k + 1))
        busy_until = i + 1 + k
    t = pd.DataFrame(rows, columns=["time", "side", "entry", "risk", "gross_pts", "net_pts", "exit", "hold"])
    t["gross_R"] = t["gross_pts"] / t["risk"]
    t["net_R"] = t["net_pts"] / t["risk"]
    return t


def summarize(t):
    if t.empty:
        return dict(trades=0)
    return dict(trades=len(t), win=round((t.net_pts > 0).mean() * 100, 1),
                avg_risk=round(t.risk.mean(), 0), gross_R=round(t.gross_R.mean(), 3),
                net_R=round(t.net_R.mean(), 3), net_pts=round(t.net_pts.sum(), 0),
                cost_R=round((t.gross_R - t.net_R).mean(), 2))


def sweep(d, grid):
    out = []
    keys = list(grid)
    for vals in itertools.product(*grid.values()):
        p = dict(zip(keys, vals))
        lg, sh, L = signals(d, p["level"], p["tol"], p["fresh"], p["min_gap"], p["filter5"])
        t = simulate(d, lg, sh, L, p["buffer"], p["sl_min"], p["sl_max"], p["rr"])
        out.append({**p, **summarize(t)})
    return pd.DataFrame(out)


if __name__ == "__main__":
    one = load_one_minute("BTCUSD")[["open", "high", "low", "close"]]
    d = prepare(one)
    grid = dict(level=["EMA50", "EMA200"], tol=[5.0], fresh=[10, 30], min_gap=[0.0, 50.0], filter5=[False, True],
                buffer=[10.0], sl_min=[50.0, 150.0, 300.0], sl_max=[300.0, 600.0], rr=[1.5, 3.0])
    res = sweep(d, grid)
    pd.set_option("display.width", 200, "display.max_rows", 500)
    print(res.sort_values("net_R", ascending=False).to_string(index=False))


# ---------------------------------------------------------------- impulse-first version
def impulse_signals(d, level="EMA50", impulse=500.0, tol=5.0, max_touches=1, filter5=False):
    """Segment starts when a 1m bar touches EMA200 (side = which side it closed). Once price
    has moved `impulse` points beyond EMA200 in that direction (the strong move), the next
    pullback that touches `level` and closes back on the trend side is a signal; at most
    max_touches per segment. For level=EMA200 the signal is the touch that ends the segment."""
    h, l, c, e50, e200 = d["h"], d["l"], d["c"], d["e50"], d["e200"]
    n = len(c)
    long_, short = np.zeros(n, bool), np.zeros(n, bool)
    side, ext, touches, prev_clear = 0, 0.0, 0, False
    for i in range(n):
        a, b = e50[i], e200[i]
        if b != b:                                   # NaN: EMA200 not ready
            continue
        if l[i] <= b <= h[i]:
            if level == "EMA200" and side and ext >= impulse and touches < max_touches:
                if side == 1 and a > b and c[i] > b:
                    long_[i] = True
                elif side == -1 and a < b and c[i] < b:
                    short[i] = True
            side, ext, touches = (1 if c[i] >= b else -1), 0.0, 0
            prev_clear = False
            continue
        if not side:
            continue
        ext = max(ext, (h[i] - b) if side == 1 else (b - l[i]))
        if level == "EMA50" and ext >= impulse and touches < max_touches:
            if side == 1 and a > b and prev_clear and l[i] <= a + tol and c[i] > a:
                long_[i] = True; touches += 1
            elif side == -1 and a < b and prev_clear and h[i] >= a - tol and c[i] < a:
                short[i] = True; touches += 1
        prev_clear = (l[i] - a > tol) if side == 1 else (a - h[i] > tol)
    if filter5:
        long_ &= d["f5_up"]
        short &= d["f5_dn"]
    L = e50 if level == "EMA50" else e200
    return long_, short, L


def impulse_sweep(d, sig_grid, stop_grid):
    out = []
    for sv in itertools.product(*sig_grid.values()):
        sp = dict(zip(sig_grid, sv))
        lg, sh, L = impulse_signals(d, **sp)
        for tv in itertools.product(*stop_grid.values()):
            tp = dict(zip(stop_grid, tv))
            t = simulate(d, lg, sh, L, **tp)
            out.append({**sp, **tp, **summarize(t)})
    return pd.DataFrame(out)
