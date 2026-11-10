"""ema_segment backtest -> one row per trade, with context features for the
variable-importance notebook (analysis/ema_segment_backtest.ipynb).

Everything is computed from CoinPilot's own data path: the same 1m history,
and the same closed 5m / 15m frames (CandlePipeline resample + add_emas) that
the strategy saw -- built once with strategy_manager.build_frames. A feature
only ever looks at bars that had CLOSED by the entry (no look-ahead), except
the explicitly post-entry MFE/MAE columns used for diagnosis.

Feature names follow Abhi's ema200_50_pullback_variable_importance notebook
where the idea is the same (diff_mins_before_touch_ema_cross_15,
is_ema_200_5_touched_during_pullback, is_ema_5_stack_favors_side, ...).
"""

import numpy as np
import pandas as pd

from config_files.instrument_config import get_contract_value
from dashboard.analytics.metrics import closed_trades
from shared.trade_manager.backtest_store import to_fills
from strategy_manager.symbol_context_manager import build_frames

EXIT_GROUPS = {"stop_loss": "stop", "take_profit": "target", "stop_at_cost": "partial + stop at cost",
               "trailing_ema9": "trailing EMA9"}   # trailing: runs saved under the old rules
FIVE, FIFTEEN, ONE = pd.Timedelta(minutes=5), pd.Timedelta(minutes=15), pd.Timedelta(minutes=1)


# ---------------------------------------------------------------- trades
def build_trades(res, account="master", strategy_id="ema_segment", reset_utc="00:00"):
    """run_backtest() result -> round trips (net of fees) joined with the strategy's signal record."""
    fills = to_fills(res["trades"], account, get_contract_value, reset_utc)
    fills.insert(0, "id", range(1, len(fills) + 1))
    closed, still_open = closed_trades(fills)
    t = closed.rename(columns={"side": "Side", "entry_price": "Entry_Price", "exit_price": "Exit_Price",
                               "exit_reason": "Exit_Reason"}).copy()
    t["Entry_Time"] = pd.to_datetime(t["entry_time"], utc=True)
    t["Exit_Time"] = pd.to_datetime(t["exit_time"], utc=True)
    t["exit_group"] = t["Exit_Reason"].map(EXIT_GROUPS).fillna(t["Exit_Reason"])
    cv = t["symbol"].map(get_contract_value)
    t["SL"], t["TP"] = t["sl"].astype(float), t["tp"].astype(float)
    t["stop_points"] = (t["Entry_Price"] - t["SL"]).abs()
    t["target_points"] = (t["TP"] - t["Entry_Price"]).abs()
    t["risk_usd"] = t["stop_points"] * t["size"] * cv
    t["r_multiple"] = t["net_pnl"] / t["risk_usd"]
    t["hold_minutes"] = (t["Exit_Time"] - t["Entry_Time"]).dt.total_seconds() / 60
    t["win"] = t["net_pnl"] > 0

    # the strategy's own record of each signal (segment stats, EMAs, previous moves)
    sig = pd.DataFrame(res["signals"].get(strategy_id, []))
    if not sig.empty:
        sig["Entry_Time"] = pd.to_datetime(sig["entry_time"], utc=True)
        sig = sig.drop_duplicates("Entry_Time", keep="last")
        keep = [c for c in sig.columns if c not in ("side", "entry_time", "entry_price", "stop_loss", "signal_id")]
        t = t.merge(sig[keep], on="Entry_Time", how="left")
        t = t.rename(columns={"touch_200_time": "Touch_200_Time", "signal_50_time": "Signal_50_Time",
                              "segment_move_pct": "Segment_Move_%"})
        for c in ("Touch_200_Time", "Signal_50_Time"):
            t[c] = pd.to_datetime(t[c], utc=True)
    return t.reset_index(drop=True), still_open


# ---------------------------------------------------------------- context
def _closed_asof(frame, bar, when):
    """Values of the last `bar`-long bar that had CLOSED by `when` (start-labelled frames)."""
    f = frame.copy()
    f.index = f.index + bar                                  # index = close time
    return f.reindex(f.index.union(pd.DatetimeIndex(when))).ffill().loc[pd.DatetimeIndex(when)]


def add_context_features(trades, one_minute):
    t = trades.copy()
    end = one_minute.index.max() + ONE
    frames = build_frames(one_minute, end)
    f5, f15 = frames["5m"], frames["15m"]
    d = np.where(t["Side"] == "Long", 1.0, -1.0)
    entry_done = t["Entry_Time"] + ONE                       # the 1m entry bar has closed

    # --- time / calendar ---
    ist = t["Entry_Time"].dt.tz_convert("Asia/Kolkata")
    t["entry_hour_ist"] = ist.dt.hour
    t["weekday"] = ist.dt.day_name().str[:3]
    t["Entry_Year"] = t["Entry_Time"].dt.year
    t["mins_touch_to_entry"] = (t["Entry_Time"] - t["Touch_200_Time"]).dt.total_seconds() / 60
    t["mins_signal_to_entry"] = (t["Entry_Time"] - t["Signal_50_Time"]).dt.total_seconds() / 60

    # --- 15m structure at entry ---
    s15 = _closed_asof(f15[["close", "high", "low", "EMA50", "EMA200"]], FIFTEEN, entry_done)
    t["dist_ema200_15_pct"] = ((t["Entry_Price"].values - s15["EMA200"].values) / s15["EMA200"].values * 100) * d
    t["ema50_200_gap_15_pct"] = ((s15["EMA50"].values - s15["EMA200"].values) / s15["EMA200"].values * 100) * d
    rng = ((f15["high"] - f15["low"]) / f15["close"] * 100).rolling(14).mean().rename("v")
    t["volatility_15m_pct"] = _closed_asof(rng.to_frame(), FIFTEEN, entry_done)["v"].values

    # --- 5m at entry: EMA stack and distance to EMA200(5m) ---
    s5 = _closed_asof(f5[["close", "EMA9", "EMA50", "EMA200"]], FIVE, entry_done)
    t["ema_50_5_at_seg_entry"], t["ema_200_5_at_seg_entry"] = s5["EMA50"].values, s5["EMA200"].values
    t["is_ema_5_stack_favors_side"] = np.where(t["Side"] == "Long", s5["EMA50"].values > s5["EMA200"].values,
                                               s5["EMA50"].values < s5["EMA200"].values)
    t["dist_ema200_5_points"] = (t["Entry_Price"].values - s5["EMA200"].values) * d
    t["is_close_beyond_ema9_5"] = np.where(t["Side"] == "Long", s5["close"].values > s5["EMA9"].values,
                                           s5["close"].values < s5["EMA9"].values)

    # --- latest 15m EMA50/EMA200 cross before the EMA200 touch, and any cross between touch and entry ---
    above = (f15["EMA50"] > f15["EMA200"]).astype(int)
    flips = above.diff().fillna(0)
    cross = pd.DataFrame({"dir": np.where(flips[flips != 0] > 0, "bull", "bear")}, index=flips[flips != 0].index + FIFTEEN)
    before, after = [], []
    for touch, entry in zip(t["Touch_200_Time"], t["Entry_Time"]):
        b = cross.loc[:touch]
        before.append((b.index[-1], b["dir"].iloc[-1]) if len(b) else (pd.NaT, None))
        a = cross.loc[touch + ONE: entry]
        after.append(a["dir"].iloc[-1] if len(a) else None)
    t["ema_cross_15_time_before_touch"] = [x[0] for x in before]
    t["ema_cross_15_dir_before_touch"] = [x[1] for x in before]
    t["diff_mins_before_touch_ema_cross_15"] = (t["Touch_200_Time"] - t["ema_cross_15_time_before_touch"]).dt.total_seconds() / 60
    t["ema_cross_15_before_confirms_side"] = ((t["Side"] == "Long") & (t["ema_cross_15_dir_before_touch"] == "bull")) | \
                                             ((t["Side"] == "Short") & (t["ema_cross_15_dir_before_touch"] == "bear"))
    t["ema_cross_15_dir_after_touch"] = after
    t["has_ema_cross_15_after_touch"] = t["ema_cross_15_dir_after_touch"].notna()

    # --- did price touch EMA200(5m) between the EMA50(15m) pullback signal and entry? ---
    touched = []
    for sig, entry in zip(t["Signal_50_Time"], t["Entry_Time"]):
        w = f5.loc[sig: entry - FIVE]
        touched.append(bool(((w["low"] <= w["EMA200"]) & (w["high"] >= w["EMA200"])).any()) if len(w) else False)
    t["is_ema_200_5_touched_during_pullback"] = touched
    return t


def add_excursions(trades, one_minute):
    """Post-entry diagnosis (NOT usable as a filter): best/worst excursion in points while the trade was open."""
    t = trades.copy()
    mfe, mae = [], []
    for side, e, x, p in zip(t["Side"], t["Entry_Time"], t["Exit_Time"], t["Entry_Price"]):
        w = one_minute.loc[e + ONE: x]
        if w.empty:
            mfe.append(np.nan)
            mae.append(np.nan)
        elif side == "Long":
            mfe.append(w["high"].max() - p)
            mae.append(p - w["low"].min())
        else:
            mfe.append(p - w["low"].min())
            mae.append(w["high"].max() - p)
    t["mfe_points"], t["mae_points"] = mfe, mae
    return t


# features a trader could actually filter on (known at entry)
ENTRY_FEATURES = [
    "Side", "Segment_Move_%", "green_candles", "red_candles", "total_candles",
    "stop_points", "target_points", "dist_ema200_15_pct", "ema50_200_gap_15_pct", "volatility_15m_pct",
    "dist_ema200_5_points", "is_ema_5_stack_favors_side", "is_close_beyond_ema9_5",
    "diff_mins_before_touch_ema_cross_15", "ema_cross_15_before_confirms_side", "has_ema_cross_15_after_touch",
    "is_ema_200_5_touched_during_pullback", "mins_touch_to_entry", "mins_signal_to_entry",
    "entry_hour_ist", "weekday", "session_belong",
]
