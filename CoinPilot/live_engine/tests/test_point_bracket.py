"""Point-based stop/target and the 5m EMA9 trailing exit."""

import pandas as pd

from strategies.ema_segment.ema_segment import EmaSegmentStrategy
from strategies.ema_segment.ema_segment_config import ema_segment_config_dict
from strategies.strategy_utils import compute_point_bracket_levels
from strategy_manager.symbol_context_manager import SymbolContextManager

CFG = ema_segment_config_dict["BTCUSD"]


def levels(side, entry, ema):
    return compute_point_bracket_levels(
        side=side, entry_price=entry, ema200_5m=ema, buffer_points=CFG["sl_ema5_buffer_points"],
        sl_min_points=CFG["sl_min_points"], sl_max_points=CFG["sl_max_points"],
        reward_risk_ratio=CFG["reward_risk_ratio"], tp_min_points=CFG["tp_min_points"],
        tp_max_points=CFG["tp_max_points"])


def test_stop_inside_range_uses_ema():
    lv = levels("Long", 100000, 99600)          # EMA+20 = 99620 -> 380 points
    assert lv.stop_loss == 99620 and lv.take_profit == 100000 + 380 * 3.5


def test_stop_clamped_to_min_and_max():
    assert levels("Long", 100000, 99900).stop_loss == 99700      # 80 pts -> 300
    assert levels("Long", 100000, 100500).stop_loss == 99700     # EMA past entry -> 300
    assert levels("Long", 100000, 98000).stop_loss == 99500      # 1980 pts -> 500
    assert levels("Short", 100000, 100100).stop_loss == 100300
    assert levels("Short", 100000, 102000).stop_loss == 100500


def test_target_range():
    assert levels("Long", 100000, 99900).take_profit == 100000 + 1050    # 300 * 3.5
    assert levels("Short", 100000, 102000).take_profit == 100000 - 1750  # 500 * 3.5


class FillOM:
    def __init__(self):
        self.orders = []

    def process_order(self, order):
        self.orders.append(order)
        return {"status": "filled", "fill_price": order["price"], "size": 1, "time": order["bar_time"]}


def _minutes(closes, start="2026-08-01 00:00"):
    idx = pd.date_range(start, periods=len(closes), freq="1min", tz="UTC")
    c = pd.Series(closes, index=idx, dtype=float)
    o = c.shift(1).fillna(c.iloc[0])
    return pd.DataFrame({"open": o, "high": pd.concat([o, c], axis=1).max(axis=1) + 5,
                         "low": pd.concat([o, c], axis=1).min(axis=1) - 5, "close": c, "volume": 1.0})


def _run(closes, entry_idx):
    one = _minutes(closes)
    ctx = SymbolContextManager("BTCUSD")
    ctx.precompute(one)
    om = FillOM()
    strat = EmaSegmentStrategy("ema_segment", om, {"BTCUSD": ctx}, {"BTCUSD": CFG})
    entry_t = one.index[entry_idx]
    entry = float(one["close"].iloc[entry_idx])
    strat.send_order({"symbol": "BTCUSD", "side": "BUY", "intent": "open", "price": entry,
                      "sl": entry - 400, "tp": entry + 1750, "bar_time": entry_t})
    for t in one.index[entry_idx + 1:]:
        ctx.advance(t)
        strat.on_minute("BTCUSD", t)
        if "BTCUSD" not in strat.positions:
            break
    return om.orders[1:], one


def test_trailing_exit_after_1000_points():
    # flat warm-up, entry at 100000, run up 1200 points, then fall back
    closes = [100000.0] * 300 + [100000 + 30 * i for i in range(1, 41)] + [101200 - 40 * i for i in range(1, 30)]
    exits, one = _run(closes, 299)
    assert len(exits) == 1 and exits[0]["reason"] == "trailing_ema9"
    t = exits[0]["bar_time"]
    assert (t + pd.Timedelta(minutes=1)).minute % 5 == 0          # on a 5m close
    assert exits[0]["price"] > 100000                               # locked in profit


def test_no_trailing_before_1000_points():
    # runs up only 800 points then falls back: no trailing exit, stop handles it
    closes = [100000.0] * 300 + [100000 + 20 * i for i in range(1, 41)] + [100800 - 40 * i for i in range(1, 40)]
    exits, _ = _run(closes, 299)
    assert len(exits) == 1 and exits[0]["reason"] == "stop_loss"
