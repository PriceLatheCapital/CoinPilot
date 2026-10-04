"""OrderManager: one per (account, strategy).

process_order(order) -> sizes (entries only) -> broker_order.place_order ->
logs a TradeRecord -> returns a status dict. A strategy never knows which
broker, which account, or whether the fill is real.

Order dict keys: symbol, contract, side (BUY/SELL), intent (open/close),
price, sl, tp, order_type, strategy_id, bar_time, reason, entry_number,
analysis, risk_pct, fixed_size, leverage, exit_fraction.
"""

import datetime as dt
import logging
import math
from dataclasses import replace as dataclass_replace
from typing import List

from shared.order_core.trade_record import TradeRecord

log = logging.getLogger("order_manager")


class OrderManager:
    def __init__(self, broker_order, risk_mgr, account_id, strategy_id, risk_profile,
                 position_sizer=None, limit_guard=None, contract_value_fn=None):
        self.broker_order = broker_order
        self.risk_mgr = risk_mgr
        self.account_id = account_id
        self.strategy_id = strategy_id
        self.risk_profile = risk_profile
        self.position_sizer = position_sizer
        self.limit_guard = limit_guard
        self.contract_value_fn = contract_value_fn or risk_mgr.get_contract_value_fn
        self.trade_log: List[TradeRecord] = []
        if limit_guard is not None:
            limit_guard.ledger.register(self)

    # ---- position state (from this manager's own fills) ----
    def open_size(self, contract):
        """Signed open contracts for `contract` (short < 0)."""
        size = 0.0
        for r in self.trade_log:
            if r.status != "filled" or (r.contract or r.symbol) != contract:
                continue
            q = float(r.size) if r.side == "BUY" else -float(r.size)
            if r.intent == "close":
                # a close never flips the position
                q = math.copysign(min(abs(q), abs(size)), q) if size else 0.0
            size += q
        return size

    def open_positions(self):
        contracts = {(r.contract or r.symbol) for r in self.trade_log}
        return {c: s for c in contracts if abs(s := self.open_size(c)) > 1e-9}

    def _leverage(self, order):
        cap = float(self.risk_profile.max_leverage or 1)
        want = float(order.get("leverage") or cap)
        return min(want, cap)

    def _allocated_capital(self, sizing):
        if sizing is not None:
            return sizing["allocated_capital"]
        if self.position_sizer is None:
            return None
        if self.position_sizer.shared_pool is not None:
            return self.position_sizer.shared_pool.pinned_ceiling(self.risk_profile)
        from shared.risk_core.capital_allocation import CapitalAllocationManager
        return self.position_sizer.capital_allocation_mgr.get_pinned_value(
            CapitalAllocationManager.allocation_key(self.account_id, self.strategy_id))

    # ---- main entry point ----
    def process_order(self, order: dict) -> dict:
        try:
            side = order["side"].upper()
            intent = order.get("intent", "open").lower()
            symbol = order["symbol"]
            contract = order.get("contract", symbol)
            trade_time = order.get("bar_time") or dt.datetime.now(dt.timezone.utc)
            sizing = None
            leverage = self._leverage(order)

            if intent == "open":
                if order.get("fixed_size") is not None:
                    ok, msg, size = True, "Fixed size order.", float(order["fixed_size"])
                elif self.position_sizer is not None:
                    risk_pct = float(order.get("risk_pct", 1.0))
                    leg = dataclass_replace(self.risk_profile,
                                            risk_pct_per_trade=self.risk_profile.risk_pct_per_trade * risk_pct)
                    sizing = self.position_sizer.size_order(order, self.account_id, self.strategy_id, leg,
                                                            current_balance=self.risk_mgr.get_balance_fn(),
                                                            leverage=leverage)
                    ok, msg, size = sizing["ok"], sizing["message"], sizing["allowed_contracts"]
                else:
                    ok, msg, size = False, "No position sizer configured.", 0
                if ok and self.limit_guard is not None:
                    ok, msg, limited = self.limit_guard.apply(order, size, self.strategy_id, self.risk_profile,
                                                              self._allocated_capital(sizing), trade_time)
                    if sizing is not None:
                        sizing["allowed_contracts"] = limited
                        sizing["ok"], sizing["message"] = ok, msg
                    size = limited
            else:
                held = abs(self.open_size(contract))
                frac = float(order.get("exit_fraction", 1.0))
                size = held if frac >= 1 else math.floor(held * frac)
                ok, msg = (size > 0), ("Close order." if size > 0 else f"Nothing open in {contract} to close.")

            if not ok:
                return {"status": "rejected", "reason": msg, "sizing": sizing}

            order = dict(order, size=int(size), leverage=leverage, intent=intent)
            order_id = self.broker_order.place_order(order)
            status = self.broker_order.get_order_details(order_id)
            fill_price = self.broker_order.get_executed_price(order_id)
            executed = self.broker_order.get_executed_size(order_id)
            fill_time = getattr(self.broker_order, "get_fill_time", lambda _id: None)(order_id) or trade_time
            fees = getattr(self.broker_order, "get_fees", lambda _id: 0.0)(order_id) or 0.0
            if status != "filled" or not executed:
                return {"status": "rejected", "reason": f"broker: {status}", "order_id": order_id, "sizing": sizing}

            analysis = dict(order.get("analysis") or {})
            if sizing is not None:
                analysis["sizing"] = sizing
            rec = TradeRecord(
                strategy_id=self.strategy_id, symbol=symbol, time=fill_time, side=side, price=float(fill_price),
                size=float(executed), status="filled", contract=contract, sl=order.get("sl"), tp=order.get("tp"),
                reason=order.get("reason"), entry_number=order.get("entry_number"), intent=intent,
                leverage=leverage, fees=float(fees), order_id=str(order_id), analysis=analysis,
            )
            self.trade_log.append(rec)
            return {"status": "filled", "order_id": order_id, "fill_price": float(fill_price), "size": float(executed),
                    "side": side, "intent": intent, "contract": contract, "symbol": symbol, "sl": order.get("sl"),
                    "tp": order.get("tp"), "leverage": leverage, "time": fill_time, "sizing": sizing,
                    "record": rec}
        except Exception as e:
            log.exception("process_order failed")
            return {"status": "error", "reason": str(e)}

    def get_trade_log(self) -> List[TradeRecord]:
        return self.trade_log

    def cancel_order(self, *args, **kwargs):
        return self.broker_order.cancel_order(*args, **kwargs)

    def modify_order(self, *args, **kwargs):
        return self.broker_order.modify_order(*args, **kwargs)

    def get_order_status(self, order_id):
        return {"status": self.broker_order.get_order_details(order_id)}
