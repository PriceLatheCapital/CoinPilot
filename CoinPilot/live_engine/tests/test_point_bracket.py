"""Point-based stop and the scale-out exits: 50% at 1.5R, stop to cost, rest at 2.5R."""

import pandas as pd

from strategies.ema_segment.ema_segment import EmaSegmentStrategy
from strategies.ema_segment.ema_segment_config import ema_segment_config_dict
from strategies.strategy_exits_bt import check_scale_out
from strategies.strategy_utils import compute_point_bracket_levels
from strategy_manager.symbol_context_manager import SymbolContextManager

CFG = ema_segment_config_dict["BTCUSD"]


def levels(side, entry, ema):
    return compute_point_bracket_levels(
        side=side, entry_price=entry, ema200_5m=ema, buffer_points=CFG["sl_ema5_buffer_points"],
        sl_min_points=CFG["sl_min_points"], sl_max_points=CFG["sl_max_points"],
        reward_risk_ratio=CFG["reward_risk_ratio"], tp_min_points=CFG["tp_min_points"] or 0.0,
        tp_max_points=CFG["tp_max_points"])


def test_stop_inside_range_uses_ema():
    lv = levels("Long", 100000, 99600)          # EMA+20 = 99620 -> 380 points
    assert lv.stop_loss == 99620 and lv.take_profit == 100000 + 380 * 2.5
    lv = levels("Long", 100000, 99530)          # EMA+20 = 99550 -> 450 points
    assert lv.stop_loss == 99550 and lv.take_profit == 100000 + 450 * 2.5


def test_stop_clamped_to_min_and_max():
    assert levels("Long", 100000, 99900).stop_loss == 99700      # 80 pts -> 300
    assert levels("Long", 100000, 100500).stop_loss == 99700     # EMA past entry -> 300
    assert levels("Long", 100000, 98000).stop_loss == 99500      # 1980 pts -> 500
    assert levels("Short", 100000, 100100).stop_loss == 100300
    assert levels("Short", 100000, 102000).stop_loss == 100500


def test_final_target_is_2_5r():
    assert CFG["reward_risk_ratio"] == 2.5 and CFG["partial_exit_r"] == 1.5 and CFG["partial_exit_fraction"] == 0.5
    assert levels("Long", 100000, 99900).take_profit == 100000 + 750      # 300 * 2.5
    assert levels("Short", 100000, 100100).take_profit == 100000 - 750
    assert levels("Short", 100000, 102000).take_profit == 100000 - 1250   # 500 * 2.5


def test_check_scale_out_order_on_one_bar():
    pos = {"side": "Long", "entry_price": 100000, "sl": 99600, "tp": 101000, "partial_tp": 100600}
    assert check_scale_out(pos, {"high": 100500, "low": 99700}) == []
    assert check_scale_out(pos, {"high": 100700, "low": 99500}) == [(99600.0, "stop_loss", "full")]   # stop first
    assert check_scale_out(pos, {"high": 101100, "low": 99900}) == [(100600.0, "partial_target", "partial"),
                                                                    (101000.0, "take_profit", "full")]
    pos.update(partial_done=True, sl=100000)
    assert check_scale_out(pos, {"high": 100700, "low": 99950}) == [(100000.0, "stop_at_cost", "full")]
    short = {"side": "Short", "entry_price": 100000, "sl": 100400, "tp": 99000, "partial_tp": 99400}
    assert check_scale_out(short, {"high": 100100, "low": 99350}) == [(99400.0, "partial_target", "partial")]


class FillOM:
    """Fills everything; a close fills exit_fraction of what is open (floored, like OrderManager)."""

    def __init__(self, size=4):
        self.orders = []
        self.open = 0

    def process_order(self, order, size=4):
        self.orders.append(order)
        if order["intent"] == "open":
            n = self.open = size
        else:
            frac = float(order.get("exit_fraction", 1.0))
            n = self.open if frac >= 1 else int(self.open * frac)
            if n == 0:
                return {"status": "rejected", "reason": "nothing to close"}
            self.open -= n
        return {"status": "filled", "fill_price": order["price"], "size": n, "time": order["bar_time"]}


def _minutes(closes, start="2026-08-01 00:00"):
    idx = pd.date_range(start, periods=len(closes), freq="1min", tz="UTC")
    c = pd.Series(closes, index=idx, dtype=float)
    o = c.shift(1).fillna(c.iloc[0])
    return pd.DataFrame({"open": o, "high": pd.concat([o, c], axis=1).max(axis=1) + 5,
                         "low": pd.concat([o, c], axis=1).min(axis=1) - 5, "close": c, "volume": 1.0})


def _run(closes, entry_idx, restore_at=None):
    """Open a long at closes[entry_idx] with a 400 point stop (2.5R target = +1000) and walk
    the minutes. restore_at: rebuild the strategy at that bar from the store-like position
    (original stop, open size) to check the plan survives a restart."""
    one = _minutes(closes)
    ctx = SymbolContextManager("BTCUSD")
    ctx.precompute(one)
    om = FillOM()
    strat = EmaSegmentStrategy("ema_segment", om, {"BTCUSD": ctx}, {"BTCUSD": CFG})
    entry_t = one.index[entry_idx]
    entry = float(one["close"].iloc[entry_idx])
    strat.send_order({"symbol": "BTCUSD", "side": "BUY", "intent": "open", "price": entry,
                      "sl": entry - 400, "tp": entry + 1000, "bar_time": entry_t})
    for i, t in enumerate(one.index[entry_idx + 1:], start=entry_idx + 1):
        ctx.advance(t)
        if restore_at is not None and i == restore_at:
            strat = EmaSegmentStrategy("ema_segment", om, {"BTCUSD": ctx}, {"BTCUSD": CFG})
            strat.positions["BTCUSD"] = {"side": "Long", "entry_price": entry, "entry_time": entry_t,
                                         "entry_time_bar": entry_t, "size": om.open, "sl": entry - 400,
                                         "tp": entry + 1000}
        strat.on_minute("BTCUSD", t)
        if "BTCUSD" not in strat.positions:
            break
    return om.orders[1:], strat


def test_half_at_1_5r_then_rest_at_2_5r():
    closes = [100000.0] * 300 + [100000 + 25 * i for i in range(1, 50)]       # straight up to +1200
    exits, strat = _run(closes, 299)
    assert [(o["reason"], o.get("exit_fraction")) for o in exits] == [("partial_target", 0.5), ("take_profit", None)]
    assert exits[0]["price"] == 100600 and exits[1]["price"] == 101000
    assert "BTCUSD" not in strat.positions


def test_stop_moves_to_cost_after_partial():
    # up to +700 (past 1.5R = 600) then back below entry: the rest exits at cost, not at the stop
    closes = [100000.0] * 300 + [100000 + 50 * i for i in range(1, 15)] + [100700 - 50 * i for i in range(1, 30)]
    exits, _ = _run(closes, 299)
    assert [o["reason"] for o in exits] == ["partial_target", "stop_at_cost"]
    assert exits[1]["price"] == 100000


def test_full_stop_before_partial():
    closes = [100000.0] * 300 + [100000 + 20 * i for i in range(1, 20)] + [100380 - 50 * i for i in range(1, 30)]
    exits, _ = _run(closes, 299)
    assert [(o["reason"], o["price"]) for o in exits] == [("stop_loss", 99600)]


def test_partial_state_survives_restart():
    # restart after the partial: the restored position (original stop) still exits at cost
    closes = [100000.0] * 300 + [100000 + 50 * i for i in range(1, 15)] + [100700 - 50 * i for i in range(1, 30)]
    exits, _ = _run(closes, 299, restore_at=320)
    assert [o["reason"] for o in exits] == ["partial_target", "stop_at_cost"]
    assert exits[1]["price"] == 100000
