"""Risk-core units: long/short ledger PnL, margin cash check, liquidation
guard, shared pool, limit guard, re-pin history."""

import tempfile
from pathlib import Path

import pandas as pd

from shared.order_core.trade_record import TradeRecord
from shared.risk_core.account_limits import AccountLimits
from shared.risk_core.capital_allocation import CapitalAllocationManager
from shared.risk_core.limit_guard import LimitGuard
from shared.risk_core.position_ledger import PositionLedger
from shared.risk_core.risk_manager import RiskManager

CV = lambda s: 0.001


class FakeOM:
    def __init__(self, sid, recs):
        self.strategy_id, self.recs = sid, recs

    def get_trade_log(self):
        return self.recs


def rec(t, side, price, size, intent):
    return TradeRecord("s", "BTCUSD", pd.Timestamp(t, tz="UTC"), side, price, size, "filled", "BTCUSD",
                       intent=intent, leverage=10)


def test_short_pnl_and_exposure():
    led = PositionLedger(CV)
    led.register(FakeOM("s", [rec("2026-01-01 01:00", "SELL", 50000, 100, "open"),
                              rec("2026-01-01 02:00", "BUY", 49000, 40, "close")]))
    st = led.stats()
    assert abs(st.realised_on(pd.Timestamp("2026-01-01").date()) - 40.0) < 1e-9     # (50000-49000)*40*0.001
    assert st.open_contracts["BTCUSD"]["size"] == -60
    assert abs(st.exposure_total - 60 * 50000 * 0.001) < 1e-9
    assert abs(st.margin_total - 300.0) < 1e-9


def test_margin_check_shrinks_and_liquidation_rejects():
    rm = RiskManager(lambda: 100.0, CV)
    ok, msg, n = rm.validate_order({"symbol": "BTCUSD", "price": 50000, "sl": 49900, "side": "BUY"}, 1000, 10)
    assert ok and n == 20                     # margin 5 USD/contract -> 20 fit in 100
    ok, msg, n = rm.validate_order({"symbol": "BTCUSD", "price": 50000, "sl": 44000, "side": "BUY"}, 1000, 10)
    assert not ok and "liquidation" in msg     # 10x long liquidates ~45250
    ok, msg, n = rm.validate_order({"symbol": "BTCUSD", "price": 50000, "sl": 50100, "side": "BUY"}, 1000, 10)
    assert not ok and "wrong side" in msg


def test_limit_guard_blocks_entries_not_exits():
    led = PositionLedger(CV)
    led.register(FakeOM("s", [rec("2026-01-01 01:00", "BUY", 50000, 10, "open"),
                              rec("2026-01-01 02:00", "SELL", 49000, 10, "close")]))
    g = LimitGuard(led, AccountLimits(max_loss_per_day_pct=0.01), lambda: 1000.0, CV)
    ok, msg, _ = g.apply({"symbol": "BTCUSD", "price": 50000}, 5, "s", None, None, pd.Timestamp("2026-01-01 03:00", tz="UTC"))
    assert not ok and "daily loss" in msg      # lost 10 = 1% of 1000


def test_repin_keeps_history():
    p = Path(tempfile.mkdtemp()) / "c.json"
    cam = CapitalAllocationManager(p)
    k = cam.shared_pool_key("master")
    assert cam.get_or_create(k, 1000, 0.9) == 900
    assert cam.get_or_create(k, 5000, 0.9) == 900          # pinned: balance ignored
    assert cam.reset(k, 2000, 0.9) == 1800
    assert cam.get_entry(k)["history"][0]["old_value"] == 900


if __name__ == "__main__":
    for f in (test_short_pnl_and_exposure, test_margin_check_shrinks_and_liquidation_rejects,
              test_limit_guard_blocks_entries_not_exits, test_repin_keeps_history):
        f()
        print("PASS", f.__name__)
