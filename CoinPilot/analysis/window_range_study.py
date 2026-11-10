"""BTCUSD 18:30-19:30 IST (13:00-14:00 UTC) window range study.

Run from the CoinPilot/ folder:
    python -m analysis.window_range_study                 # last 30 complete days, horizon = 23:59 UTC
    python -m analysis.window_range_study --days 60 --horizon-hours 4 --close-tf 5min --refresh

Definitions (all on CoinPilot's 1m Delta history, points = USD price, no fees):
  * Window range: H = max high, L = min low of the 1m bars 13:00..13:59 UTC.
    The range is only known at 14:00, so "breaks" are counted from 14:00 to the
    horizon end (default 23:59 UTC the same day). Bars inside the window cannot
    break the window range by construction.
  * Breakout (part 1): up-break = first 1m bar after 14:00 with high > H;
    down-break = first bar with low < L. A day can have both.
      ext_up   = max high after the up-break - H   (best case, MFE for a buy stop at H)
      close_up = horizon close - H                  (hold-to-horizon result of that buy stop)
    and the mirror for the low (points measured as positive = in the trade's favour).
  * Sweep of the high -> sell (part 2): after the up-break, the first bar of the
    close timeframe (--close-tf, default 1min) that CLOSES back below H (it may be the
    break bar itself). Short at that close. Then:
      hit         = low < L before the horizon end
      pts_down    = entry - min low after entry (MFE of the short)
      pts_below_L = L - min low after entry, if L broke
      mae         = max high after entry - entry (heat taken)
      close_pnl   = entry - horizon close (hold-to-horizon)
    Mirror for the low: break below L, close back above L, buy, does it break H.
"""

import argparse

import numpy as np
import pandas as pd

from shared.data_fetcher.history_loader import load_one_minute, update_history
from shared.execution_cost.cost_model import DeltaCostModel  # noqa: F401  (fee constants documented there)

WIN_START, WIN_END = "13:00", "14:00"          # UTC == 18:30-19:30 IST
TAKER, GST = 0.0005, 0.18                       # shared/execution_cost/cost_model.py


def _first(mask):
    idx = np.flatnonzero(mask.to_numpy())
    return mask.index[idx[0]] if len(idx) else None


def _closes(bars, tf):
    if tf in ("1min", "1T"):
        out = bars["close"].to_frame()
        out["end"] = out.index + pd.Timedelta(minutes=1)
        return out
    # index = bar open time (Delta convention used by the pipeline); closed bars only
    r = bars["close"].resample(tf, label="left", closed="left").last().dropna().to_frame()
    r["end"] = r.index + pd.Timedelta(tf)
    return r[r["end"] <= bars.index[-1] + pd.Timedelta(minutes=1)]


def _sweep(post, level, other, side, close_tf, h_close):
    """side='sell': break above level(H), close back below, target other(L). 'buy' is the mirror."""
    up = side == "sell"
    brk = _first(post["high"] > level) if up else _first(post["low"] < level)
    row = {"swept": False}
    if brk is None:
        return row
    cl = _closes(post, close_tf)
    cl = cl[cl["end"] > brk]                              # bar containing or after the break
    back = cl[(cl["close"] < level) if up else (cl["close"] > level)]
    if back.empty:
        return row
    entry_t, entry = back["end"].iloc[0], back["close"].iloc[0]
    after = post[post.index >= entry_t]
    row.update(swept=True, break_time=brk, entry_time=entry_t, entry=entry,
               mins_to_reclaim=(entry_t - brk).total_seconds() / 60)
    if after.empty:
        row.update(hit=False, pts_fav=0.0, pts_beyond=np.nan, mae=0.0, close_pnl=0.0)
        return row
    lo, hi = after["low"].min(), after["high"].max()
    if up:
        hit = lo < other
        row.update(hit=hit, pts_fav=entry - lo, pts_beyond=(other - lo) if hit else np.nan,
                   mae=hi - entry, close_pnl=entry - h_close,
                   hit_time=_first(after["low"] < other) if hit else None)
    else:
        hit = hi > other
        row.update(hit=hit, pts_fav=hi - entry, pts_beyond=(hi - other) if hit else np.nan,
                   mae=entry - lo, close_pnl=h_close - entry,
                   hit_time=_first(after["high"] > other) if hit else None)
    return row


def analyse_day(df, day, horizon_hours=None, close_tf="1min"):
    d = pd.Timestamp(day).tz_localize("UTC") if pd.Timestamp(day).tzinfo is None else pd.Timestamp(day)
    ws, we = d + pd.Timedelta(WIN_START + ":00"), d + pd.Timedelta(WIN_END + ":00")
    he = we + pd.Timedelta(hours=horizon_hours) if horizon_hours else d + pd.Timedelta(days=1)
    win = df[(df.index >= ws) & (df.index < we)]
    post = df[(df.index >= we) & (df.index < he)]
    if len(win) < 55 or post.empty:
        return None
    H, L = win["high"].max(), win["low"].min()
    hc = post["close"].iloc[-1]
    r = {"date": d.date(), "H": H, "L": L, "range": H - L, "horizon_close": hc,
         "post_bars": len(post)}
    ub, db = _first(post["high"] > H), _first(post["low"] < L)
    r["up_break"], r["down_break"] = ub is not None, db is not None
    r["up_break_time"], r["down_break_time"] = ub, db
    r["first_break"] = ("up" if ub is not None and (db is None or ub <= db) else
                        "down" if db is not None else "none")
    r["ext_up"] = post.loc[ub:, "high"].max() - H if ub is not None else np.nan
    r["ext_down"] = L - post.loc[db:, "low"].min() if db is not None else np.nan
    r["close_up"] = hc - H if ub is not None else np.nan
    r["close_down"] = L - hc if db is not None else np.nan
    for side, lvl, oth in (("sell", H, L), ("buy", L, H)):
        for k, v in _sweep(post, lvl, oth, side, close_tf, hc).items():
            r[f"{side}_{k}"] = v
    return r


def run(days=30, horizon_hours=None, close_tf="1min", refresh=False, symbol="BTCUSD"):
    if refresh:
        update_history(symbol)
    df = load_one_minute(symbol)
    last = df.index[-1]
    end_day = last.normalize()
    horizon_end_today = end_day + (pd.Timedelta(WIN_END + ":00") + pd.Timedelta(hours=horizon_hours)
                                   if horizon_hours else pd.Timedelta(days=1))
    if last + pd.Timedelta(minutes=1) < horizon_end_today:
        end_day -= pd.Timedelta(days=1)                 # today's horizon not finished yet
    day_list = pd.date_range(end=end_day, periods=days, freq="D")
    df = df[df.index >= day_list[0]]
    rows = [r for d in day_list if (r := analyse_day(df, d, horizon_hours, close_tf)) is not None]
    return pd.DataFrame(rows)


def summarise(t):
    n = len(t)
    s = {"days": n, "first_day": t["date"].min(), "last_day": t["date"].max(),
         "avg_range": t["range"].mean(), "median_range": t["range"].median()}
    for side, col, ext, cl in (("up", "up_break", "ext_up", "close_up"),
                               ("down", "down_break", "ext_down", "close_down")):
        b = t[t[col]]
        s[f"{side}_breaks"] = len(b)
        s[f"{side}_break_rate"] = len(b) / n
        s[f"{side}_ext_total"] = b[ext].sum()
        s[f"{side}_ext_avg"] = b[ext].mean()
        s[f"{side}_ext_median"] = b[ext].median()
        s[f"{side}_holdclose_total"] = b[cl].sum()
        s[f"{side}_holdclose_avg"] = b[cl].mean()
    s["both_broken"] = int((t["up_break"] & t["down_break"]).sum())
    s["neither_broken"] = int((~t["up_break"] & ~t["down_break"]).sum())
    s["first_break_up"] = int((t["first_break"] == "up").sum())
    s["first_break_down"] = int((t["first_break"] == "down").sum())
    for side in ("sell", "buy"):
        sw = t[t[f"{side}_swept"].fillna(False).astype(bool)]
        hit = sw[sw[f"{side}_hit"].astype(bool)]
        s[f"{side}_sweeps"] = len(sw)
        s[f"{side}_hits"] = len(hit)
        s[f"{side}_hit_rate"] = len(hit) / len(sw) if len(sw) else np.nan
        s[f"{side}_pts_fav_total"] = sw[f"{side}_pts_fav"].sum()
        s[f"{side}_pts_fav_avg"] = sw[f"{side}_pts_fav"].mean()
        s[f"{side}_pts_beyond_avg_when_hit"] = hit[f"{side}_pts_beyond"].mean()
        s[f"{side}_mae_avg"] = sw[f"{side}_mae"].mean()
        s[f"{side}_holdclose_total"] = sw[f"{side}_close_pnl"].sum()
        s[f"{side}_holdclose_avg"] = sw[f"{side}_close_pnl"].mean()
        s[f"{side}_holdclose_winrate"] = (sw[f"{side}_close_pnl"] > 0).mean() if len(sw) else np.nan
    s["avg_price"] = t["horizon_close"].mean()
    s["round_trip_fee_pts"] = 2 * TAKER * (1 + GST) * s["avg_price"]
    return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--horizon-hours", type=float, default=None, help="default: to 23:59 UTC")
    ap.add_argument("--close-tf", default="1min")
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--out", default=None, help="csv path for the per-day table")
    a = ap.parse_args()
    t = run(a.days, a.horizon_hours, a.close_tf, a.refresh)
    pd.set_option("display.width", 250, "display.max_columns", 40)
    cols = ["date", "H", "L", "range", "first_break", "ext_up", "ext_down", "close_up", "close_down",
            "sell_swept", "sell_hit", "sell_pts_fav", "sell_mae", "buy_swept", "buy_hit", "buy_pts_fav", "buy_mae"]
    print(t[cols].round(1).to_string(index=False))
    print()
    for k, v in summarise(t).items():
        print(f"{k:32s} {v:,.2f}" if isinstance(v, (float, np.floating)) else f"{k:32s} {v}")
    if a.out:
        t.to_csv(a.out, index=False)


if __name__ == "__main__":
    main()
