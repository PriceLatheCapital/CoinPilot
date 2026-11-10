"""EMA200 -> EMA50 segment strategy (the strategy the old live bot ran).

Entry logic is a line-for-line port of app/strategy/segment_strategy.py's
generate_signals(), restructured to run bar by bar so the backtest and the
live engine call the exact same code:

  on_bar(15m bar i)     -- the body of generate_signals' loop for bar i
                           (segment start on EMA200 touch, segment stats,
                           EMA50 pullback signal candle, better-candle swap)
  on_minute(1m bar M)   -- the 1-minute breakout confirmation: a 1m CLOSE
                           beyond the signal candle's high/low (+buffer)
                           triggers the entry on that minute

Stop (strategy_utils.compute_point_bracket_levels): just beyond the 5-minute
EMA200 (+buffer points), its distance R clamped to sl_min_points..sl_max_points
(300..500). The entry price is the confirming 1m close -- the old bot sent a
market order at that moment too.

Exits (strategy_exits_bt.check_scale_out, checked on every closed 1m bar --
the same call in the backtest and in the live engine, every mode):
  * stop: the whole position at the stop.
  * partial: at partial_exit_r (1.5R) close partial_exit_fraction (50%), then
    move the stop on the rest to cost (the entry price, fees not included).
  * final target: the rest at reward_risk_ratio (2.5R).
The partial level comes from entry + the ORIGINAL stop and whether it already
happened is read from the 1m bars since entry, so it survives a restart. In
paper/live the exchange bracket still holds the original stop and the 2.5R
target; the partial and the stop at cost are reduce-only market closes sent
by the engine.

parity: live_engine/tests/test_strategy_parity.py runs this class over
history and checks it finds exactly the signals generate_signals() finds.
"""

import numpy as np
import pandas as pd

from strategies.base_strategy import BaseStrategy
from strategies.strategy_exits_bt import check_scale_out
from strategies.strategy_utils import compute_point_bracket_levels

FIFTEEN = pd.Timedelta(minutes=15)


def _near_touch(high, low, ema, tolerance_points):
    return high >= ema - tolerance_points and low <= ema + tolerance_points


def _previous_moves(df, current_position, reference_price):
    current_time = df.index[current_position]
    previous_data = df.iloc[:current_position]
    output = {}
    for hours in (1, 4, 8):
        window = previous_data.loc[previous_data.index >= current_time - pd.Timedelta(hours=hours)]
        prefix = f"previous_{hours}h"
        if window.empty:
            output[f"{prefix}_up_pct"] = np.nan
            output[f"{prefix}_down_pct"] = np.nan
            continue
        high = float(window["high"].max())
        low = float(window["low"].min())
        output[f"{prefix}_up_pct"] = ((high - reference_price) / reference_price) * 100
        output[f"{prefix}_down_pct"] = ((reference_price - low) / reference_price) * 100
    return output


class SegmentState:
    def __init__(self):
        self.segment = None
        self.waiting = None
        self.last_15m = None          # (timestamp, row) of the last processed 15m bar


class EmaSegmentStrategy(BaseStrategy):
    timeframe = "15m"

    def __init__(self, strategy_id, order_manager_obj, context_managers, config):
        super().__init__(strategy_id, order_manager_obj, context_managers, config)
        self.state = {s: SegmentState() for s in context_managers}
        self.signals = []             # every confirmed signal (dicts), for parity + reporting

    # ------------------------------------------------------------------ 15m
    def on_bar(self, symbol, tf, minute):
        if tf != self.timeframe:
            return
        cfg = self.symbol_config(symbol)
        st = self.state[symbol]
        data = self.ctx[symbol].frame("15m", minute)
        if data.empty:
            return
        timestamp = data.index[-1]
        if st.last_15m is not None and timestamp <= st.last_15m[0]:
            return
        row = data.iloc[-1]
        i = len(data) - 1
        st.last_15m = (timestamp, row)

        o, h, l, c = map(float, (row["open"], row["high"], row["low"], row["close"]))
        ema50, ema200 = row["EMA50"], row["EMA200"]
        if pd.isna(ema50) or pd.isna(ema200):
            return
        ema50, ema200 = float(ema50), float(ema200)

        touched_200 = h >= ema200 and l <= ema200
        touched_50 = _near_touch(h, l, ema50, cfg["ema50_tolerance_points"])
        green, red = c > o, c < o

        if touched_200:
            side = "Long" if c >= ema200 else "Short"
            st.segment = {
                "side": side, "touch_time": timestamp, "touch_price": ema200,
                "highest_high": h, "lowest_low": l,
                "green_count": int(green), "red_count": int(red),
                "total_candles": 1, "max_move_pct": 0.0,
                **_previous_moves(data, i, ema200),
            }
            st.waiting = None
            return

        seg = st.segment
        if seg is None:
            return

        seg["highest_high"] = max(seg["highest_high"], h)
        seg["lowest_low"] = min(seg["lowest_low"], l)
        seg["green_count"] += int(green)
        seg["red_count"] += int(red)
        seg["total_candles"] += 1

        if seg["side"] == "Long":
            move = ((seg["highest_high"] - seg["touch_price"]) / seg["touch_price"]) * 100
        else:
            move = ((seg["touch_price"] - seg["lowest_low"]) / seg["touch_price"]) * 100
        seg["max_move_pct"] = max(seg["max_move_pct"], move)

        if seg["side"] == "Long":
            segment_ok = (seg["max_move_pct"] >= cfg["min_segment_move_pct"]
                          and seg["green_count"] >= cfg["min_green_candles"] and ema50 > ema200)
        else:
            segment_ok = (seg["max_move_pct"] >= cfg["min_segment_move_pct"]
                          and seg["red_count"] >= cfg["min_red_candles"] and ema50 < ema200)

        w = st.waiting
        if touched_50 and segment_ok and w is None:
            if seg["side"] == "Long" and green:
                st.waiting = {"side": "Long", "signal_time": timestamp, "signal_high": h, "signal_low": l,
                              "segment": seg.copy(), "row": row}
            elif seg["side"] == "Short" and red:
                st.waiting = {"side": "Short", "signal_time": timestamp, "signal_high": h, "signal_low": l,
                              "segment": seg.copy(), "row": row}
        elif w is not None:
            if w["side"] == "Long" and touched_50 and green and h < w["signal_high"]:
                w.update(signal_time=timestamp, signal_high=h, signal_low=l, segment=seg.copy())
            elif w["side"] == "Short" and touched_50 and red and l > w["signal_low"]:
                w.update(signal_time=timestamp, signal_high=h, signal_low=l, segment=seg.copy())
        if st.waiting is not None:
            # the old code reads session/EMAs from the bar being processed when
            # the breakout window is scanned -- keep the same row for the signal
            st.waiting["row"] = row
            st.waiting["armed_from"] = timestamp + FIFTEEN

    # ------------------------------------------------------------------ 1m
    def on_minute(self, symbol, minute):
        bar = self.ctx[symbol].minute_bar(minute)
        pos = self.positions.get(symbol)
        if pos is not None and minute > pos["entry_time_bar"]:
            self._manage_exits(symbol, minute, bar, pos)
        self._check_armed_entry(symbol, minute, bar)

    def _exit_plan(self, symbol, minute, pos):
        """Fill in the partial-target fields of an open position. Built from entry and
        the ORIGINAL stop, so a position restored after a restart gets the same plan;
        whether the partial already happened is read from the 1m bars since entry."""
        if "partial_tp" in pos:
            return
        cfg = self.symbol_config(symbol)
        entry = float(pos["entry_price"])
        risk = abs(entry - float(pos["sl"]))
        sign = 1 if pos["side"] == "Long" else -1
        pos["risk_points"] = risk
        pos["partial_tp"] = entry + sign * cfg["partial_exit_r"] * risk
        before = self.ctx[symbol].frame("1m", minute).loc[pos["entry_time_bar"]:minute].iloc[1:-1]
        best = (before["high"].max() - entry) if sign > 0 else (entry - before["low"].min())
        pos["partial_done"] = bool(len(before)) and float(best) >= cfg["partial_exit_r"] * risk
        if pos["partial_done"]:
            pos["sl"] = entry

    def _manage_exits(self, symbol, minute, bar, pos):
        cfg = self.symbol_config(symbol)
        self._exit_plan(symbol, minute, pos)
        close_side = "SELL" if pos["side"] == "Long" else "BUY"
        for price, reason, kind in check_scale_out(pos, bar):
            order = {"symbol": symbol, "side": close_side, "intent": "close", "price": price,
                     "bar_time": minute, "reason": reason, "order_type": "MARKET"}
            if kind == "partial":
                order["exit_fraction"] = cfg["partial_exit_fraction"]
                res = self.send_order(order)
                # the rule holds even if the position was too small to split (1 contract)
                pos["partial_done"] = True
                pos["sl"] = float(pos["entry_price"])
                self.note(minute, "stop_moved", f"{symbol} stop moved to cost {pos['sl']:.2f}",
                          partial_status=res.get("status"))
                if symbol not in self.positions:
                    return
            else:
                self.send_order(order)
                return

    def _check_armed_entry(self, symbol, minute, bar):
        st = self.state[symbol]
        w = st.waiting
        if w is None or minute < w["armed_from"]:
            return
        cfg = self.symbol_config(symbol)
        one_close = float(bar["close"])
        if w["side"] == "Long":
            entry, stop = w["signal_high"] + cfg["breakout_buffer"], w["signal_low"]
            fired = one_close > entry
        else:
            entry, stop = w["signal_low"] - cfg["breakout_buffer"], w["signal_high"]
            fired = one_close < entry
        if not fired:
            return

        row, seg = w["row"], w["segment"]
        signal = {
            "side": w["side"],
            "touch_200_time": seg["touch_time"].isoformat(), "touch_200_price": float(seg["touch_price"]),
            "signal_50_time": w["signal_time"].isoformat(), "entry_time": minute.isoformat(),
            "session_belong": str(row["session_belong"]),
            "segment_move_pct": float(seg["max_move_pct"]),
            "green_candles": int(seg["green_count"]), "red_candles": int(seg["red_count"]),
            "total_candles": int(seg["total_candles"]),
            **{k: float(seg[k]) for k in seg if k.startswith("previous_")},
            "ema50_at_entry": float(row["EMA50"]), "ema200_at_entry": float(row["EMA200"]),
            "entry_price": float(entry), "stop_loss": float(stop),
        }
        signal["signal_id"] = (f"{signal['side']}|{signal['signal_50_time']}|"
                               f"{signal['entry_time']}|{signal['entry_price']:.8f}")
        self.signals.append(signal)
        st.segment = None
        st.waiting = None
        self._enter(symbol, minute, one_close, signal, cfg)

    def _enter(self, symbol, minute, fill_ref_price, signal, cfg):
        if symbol in self.positions:
            self.note(minute, "signal_skipped", f"{signal['side']} signal while a position is open", signal=signal)
            return
        five = self.ctx[symbol].frame("5m", minute)
        ema200_5m = five["EMA200"].iloc[-1] if not five.empty else np.nan
        if pd.isna(ema200_5m):
            self.note(minute, "signal_skipped", "5-minute EMA200 not ready yet", signal=signal)
            return
        levels = compute_point_bracket_levels(
            side=signal["side"], entry_price=fill_ref_price, ema200_5m=float(ema200_5m),
            buffer_points=cfg["sl_ema5_buffer_points"],
            sl_min_points=cfg["sl_min_points"], sl_max_points=cfg["sl_max_points"],
            reward_risk_ratio=cfg["reward_risk_ratio"],
            tp_min_points=cfg.get("tp_min_points") or 0.0, tp_max_points=cfg.get("tp_max_points"),
        )
        signal.update(order_stop_loss=levels.stop_loss, order_take_profit=levels.take_profit,
                      ema200_5m=float(ema200_5m), order_ref_price=fill_ref_price)
        self.note(minute, "signal", f"{signal['side']} {symbol} @ {fill_ref_price:.2f}", signal=signal)
        self.send_order({
            "symbol": symbol, "side": "BUY" if signal["side"] == "Long" else "SELL", "intent": "open",
            "price": fill_ref_price, "sl": levels.stop_loss, "tp": levels.take_profit,
            "order_type": "MARKET", "bar_time": minute, "reason": "ema_segment_breakout",
            "entry_number": 1, "leverage": cfg["leverage"],
            "analysis": {"signal_id": signal["signal_id"], "signal": signal},
        })

    def on_order_filled(self, order, result):
        super().on_order_filled(order, result)
        pos = self.positions.get(order["symbol"])
        if pos is not None and order.get("intent") == "open" and result.get("status") == "filled":
            pos["entry_time_bar"] = order["bar_time"]
