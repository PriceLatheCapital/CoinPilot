"""Simulated broker for backtests. Same interface as DeltaOrders.
Fills at the order price with slippage against you, taker fee on notional."""

import itertools

from shared.execution_cost.cost_model import DeltaCostModel
from shared.execution_cost.slippage_model import SlippageModel


class BacktestOrders:
    def __init__(self, account, contract_value_fn, cost_model=None, slippage_model=None):
        self.account = account
        self.contract_value_fn = contract_value_fn
        self.cost = cost_model or DeltaCostModel()
        self.slip = slippage_model or SlippageModel()
        self._ids = itertools.count(1)
        self._results = {}
        self._pos = {}          # contract -> (signed size, avg, leverage)

    def place_order(self, order):
        oid = f"BT-{next(self._ids)}"
        side = order["side"].upper()
        size = int(order["size"])
        symbol = order["symbol"]
        contract = order.get("contract", symbol)
        cv = self.contract_value_fn(symbol)
        price = self.slip.apply(float(order["price"]), side, symbol)
        fee = self.cost.fee(price * size * cv, maker=False)
        self.account.fees += fee

        signed = size if side == "BUY" else -size
        cur, avg, lev = self._pos.get(contract, (0, 0.0, float(order.get("leverage", 1))))
        if cur == 0 or (cur > 0) == (signed > 0):
            new = cur + signed
            avg = (avg * abs(cur) + price * abs(signed)) / abs(new)
            self.account.margin_locked += abs(signed) * price * cv / max(lev, 1)
            self._pos[contract] = (new, avg, lev)
        else:
            q = min(abs(signed), abs(cur))
            direction = 1 if cur > 0 else -1
            self.account.realised += (price - avg) * q * cv * direction
            self.account.margin_locked -= q * avg * cv / max(lev, 1)
            new = cur - direction * q
            self._pos[contract] = (new, avg if new else 0.0, lev)
        self._results[oid] = {"status": "filled", "price": price, "size": size, "fee": fee}
        return oid

    def get_order_details(self, order_id):
        return self._results[order_id]["status"]

    def get_executed_price(self, order_id):
        return self._results[order_id]["price"]

    def get_executed_size(self, order_id):
        return self._results[order_id]["size"]

    def get_fees(self, order_id):
        return self._results[order_id]["fee"]

    def cancel_order(self, *a, **k):
        return None

    def modify_order(self, *a, **k):
        return None
