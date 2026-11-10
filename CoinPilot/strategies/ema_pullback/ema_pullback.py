"""1-minute EMA50 / EMA200 pullback (research strategy; not in live_config).

Idea: once BTC is trending, a pullback to the 1m EMA50 (or EMA200) acts as
support in an uptrend / resistance in a downtrend.

On every closed 1m bar M (all in on_minute, so backtest and live run the same code):
  * trend   : 1m EMA50 above EMA200 by min_ema_gap_points -> long side only;
              below -> short side only. Optional 5m filter: last closed 5m bar
              close > EMA50 > EMA200 (long) / close < EMA50 < EMA200 (short).
  * pullback: the previous fresh_bars 1m bars stayed clear of the touch EMA
              (lows above it + tolerance for a long), then bar M touches it
              (low <= EMA + tolerance) and CLOSES back on the trend side.
  * entry   : market at M's close.
  * stop    : beyond min(M's low, EMA) by sl_buffer_points (long; mirrored for
              short), widened to sl_min_points, signal skipped if wider than
              sl_max_points. Target = reward_risk_ratio x risk.
Impulse-first setup (impulse_points set -- Abhi's rule: a strong move away from
the 1m EMA200 first, then the pullback):
  * a 1m bar touching EMA200 starts a segment on the side it closed;
  * once price has gone impulse_points beyond EMA200 in that direction, the
    next bar that touches the touch EMA from the trend side (previous bar clear
    of it) and closes back beyond it is the signal (max_touches per segment);
    with touch_ema = EMA200 the signal is the touch that ends the segment.
  fresh_bars / min_ema_gap_points are not used in this mode.

Exits: stop / target via strategy_exits_bt.check_sl_tp on every later 1m bar,
or a market close after max_hold_minutes.

1m EMAs are kept incrementally (pandas ewm adjust=False recursion, seeded from
the stored 1m history on the first bar seen), identical to shared.indicators.ema.
"""

from collections import deque

import pandas as pd

from strategies.base_strategy import BaseStrategy
from strategies.strategy_exits_bt import check_sl_tp

ONE_MIN = pd.Timedelta(minutes=1)


class _Ema:
    def __init__(self, span):
        self.span, self.alpha, self.value, self.count = span, 2.0 / (span + 1), None, 0

    def update(self, x):
        self.value = x if self.value is None else self.alpha * x + (1 - self.alpha) * self.value
        self.count += 1
        return self.ready

    @property
    def ready(self):
        return self.count >= self.span


class PullbackState:
    def __init__(self, fresh_bars):
        self.e50, self.e200 = _Ema(50), _Ema(200)
        self.last = None                          # last 1m bar folded into the EMAs
        self.clear_above = deque(maxlen=fresh_bars)
        self.clear_below = deque(maxlen=fresh_bars)
        self.seg_side, self.seg_ext, self.seg_touches, self.prev_clear = 0, 0.0, 0, False


class EmaPullbackStrategy(BaseStrategy):
    timeframe = "5m"                              # on_bar unused; all work happens on 1m bars

    def __init__(self, strategy_id, order_manager_obj, context_managers, config):
        super().__init__(strategy_id, order_manager_obj, context_managers, config)
        self.state = {s: PullbackState(int(self.symbol_config(s)["fresh_bars"])) for s in context_managers}
        self.signals = []

    def on_bar(self, symbol, tf, minute):
        return

    # ------------------------------------------------------------------ 1m
    def on_minute(self, symbol, minute):
        bar = self.ctx[symbol].minute_bar(minute)
        exited = False
        pos = self.positions.get(symbol)
        if pos is not None and minute > pos["entry_time_bar"]:
            hit = check_sl_tp(pos, bar)
            if hit is None and minute - pos["entry_time_bar"] >= pd.Timedelta(
                    minutes=self.symbol_config(symbol)["max_hold_minutes"]):
                hit = float(bar["close"]), "time_exit"
            if hit is not None:
                price, reason = hit
                self.send_order({
                    "symbol": symbol, "side": "SELL" if pos["side"] == "Long" else "BUY", "intent": "close",
                    "price": price, "bar_time": minute, "reason": reason, "order_type": "MARKET",
                })
                exited = True
        signal = self._update_and_signal(symbol, minute, bar)
        if signal is not None and not exited and symbol not in self.positions:
            self._enter(symbol, minute, signal)

    def _seed(self, symbol, minute):
        st, cfg = self.state[symbol], self.symbol_config(symbol)
        hist = self.ctx[symbol].frame("1m", minute)
        hist = hist.iloc[:-1] if len(hist) and hist.index[-1] == minute else hist
        for ts, row in hist.iterrows():
            self._fold(st, cfg, float(row["high"]), float(row["low"]), float(row["close"]))
            st.last = ts

    def _fold(self, st, cfg, h, l, c):
        """Add one bar to the EMAs and the 'stayed clear' windows; returns the EMAs before/after."""
        st.e50.update(c)
        st.e200.update(c)
        if st.e50.ready and st.e200.ready:
            L = st.e50.value if cfg["touch_ema"] == "EMA50" else st.e200.value
            tol = cfg["touch_tolerance_points"]
            st.clear_above.append(l - L > tol)
            st.clear_below.append(L - h > tol)
        if cfg.get("impulse_points") is not None and st.e200.ready:
            return self._impulse_step(st, cfg, h, l, c)
        return None

    def _impulse_step(self, st, cfg, h, l, c):
        """Advance the EMA200 segment by one bar; returns "Long"/"Short" on a signal bar."""
        a, b, tol = st.e50.value, st.e200.value, cfg["touch_tolerance_points"]
        imp, level = cfg["impulse_points"], cfg["touch_ema"]
        side = None
        if l <= b <= h:
            if level == "EMA200" and st.seg_side and st.seg_ext >= imp and st.seg_touches < cfg["max_touches"]:
                if st.seg_side == 1 and a > b and c > b:
                    side = "Long"
                elif st.seg_side == -1 and a < b and c < b:
                    side = "Short"
            st.seg_side, st.seg_ext, st.seg_touches, st.prev_clear = (1 if c >= b else -1), 0.0, 0, False
            return side
        if not st.seg_side:
            return None
        st.seg_ext = max(st.seg_ext, (h - b) if st.seg_side == 1 else (b - l))
        if level == "EMA50" and st.seg_ext >= imp and st.seg_touches < cfg["max_touches"] and st.prev_clear:
            if st.seg_side == 1 and a > b and l <= a + tol and c > a:
                side = "Long"
            elif st.seg_side == -1 and a < b and h >= a - tol and c < a:
                side = "Short"
            if side:
                st.seg_touches += 1
        st.prev_clear = (l - a > tol) if st.seg_side == 1 else (a - h > tol)
        return side

    def _update_and_signal(self, symbol, minute, bar):
        st, cfg = self.state[symbol], self.symbol_config(symbol)
        if st.last is None:
            self._seed(symbol, minute)
        if st.last is not None and minute <= st.last:
            return None
        h, l, c = float(bar["high"]), float(bar["low"]), float(bar["close"])
        was_above, was_below = list(st.clear_above), list(st.clear_below)
        impulse_side = self._fold(st, cfg, h, l, c)
        st.last = minute
        if not (st.e50.ready and st.e200.ready):
            return None
        e50, e200 = st.e50.value, st.e200.value
        L = e50 if cfg["touch_ema"] == "EMA50" else e200
        if cfg.get("impulse_points") is not None:
            side = impulse_side
        else:
            if len(was_above) < int(cfg["fresh_bars"]):
                return None
            tol, gap = cfg["touch_tolerance_points"], cfg["min_ema_gap_points"]
            side = None
            if e50 > e200 + gap and all(was_above) and l <= L + tol and c > L:
                side = "Long"
            elif e50 < e200 - gap and all(was_below) and h >= L - tol and c < L:
                side = "Short"
        if side is None:
            return None
        if cfg["filter_5m"]:
            five = self.ctx[symbol].last_bar("5m", minute)
            if five is None or pd.isna(five["EMA200"]):
                return None
            fc, f50, f200 = float(five["close"]), float(five["EMA50"]), float(five["EMA200"])
            if side == "Long" and not (fc > f50 > f200):
                return None
            if side == "Short" and not (fc < f50 < f200):
                return None

        buf = cfg["sl_buffer_points"]
        stop = (min(l, L) - buf) if side == "Long" else (max(h, L) + buf)
        risk = abs(c - stop)
        if risk > cfg["sl_max_points"]:
            self.note(minute, "signal_skipped", f"{side} stop {risk:.0f} pts > sl_max_points")
            return None
        risk = max(risk, cfg["sl_min_points"])
        sgn = 1 if side == "Long" else -1
        signal = {
            "side": side, "entry_time": minute.isoformat(), "touch_ema": cfg["touch_ema"],
            "ema_level": float(L), "ema50_1m": float(e50), "ema200_1m": float(e200),
            "entry_price": c, "stop_loss": c - sgn * risk, "take_profit": c + sgn * cfg["reward_risk_ratio"] * risk,
            "risk_points": risk, "impulse_points": cfg.get("impulse_points"),
        }
        signal["signal_id"] = f"{side}|{signal['entry_time']}|{c:.8f}"
        return signal

    def _enter(self, symbol, minute, signal):
        cfg = self.symbol_config(symbol)
        self.signals.append(signal)
        self.note(minute, "signal", f"{signal['side']} {symbol} @ {signal['entry_price']:.2f}", signal=signal)
        self.send_order({
            "symbol": symbol, "side": "BUY" if signal["side"] == "Long" else "SELL", "intent": "open",
            "price": signal["entry_price"], "sl": signal["stop_loss"], "tp": signal["take_profit"],
            "order_type": "MARKET", "bar_time": minute, "reason": f"ema_pullback_{signal['touch_ema'].lower()}",
            "entry_number": 1, "leverage": cfg["leverage"],
            "analysis": {"signal_id": signal["signal_id"], "signal": signal},
        })

    def on_order_filled(self, order, result):
        super().on_order_filled(order, result)
        pos = self.positions.get(order["symbol"])
        if pos is not None and order.get("intent") == "open" and result.get("status") == "filled":
            pos["entry_time_bar"] = order["bar_time"]
