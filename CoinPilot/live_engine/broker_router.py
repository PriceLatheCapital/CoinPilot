"""Where each order goes.

One StrategyGateway per strategy is that strategy's `order_manager`. Every
execution mode has its own OrderManager ("book"), its own account id in the
store, its own sizing balance and its own ledger:

  signal -> account 'signals'      -- SignalExecution: no order, simulated fill
  paper  -> account 'master_paper' -- DeltaOrders on Delta TESTNET
  live   -> account 'master'       -- DeltaOrders on Delta PRODUCTION

The mode is chosen when a position OPENS (live_config.json `execution`) and
every exit goes to the book that holds the position, even if the switch is
flipped mid-trade.
"""

import itertools
import logging

log = logging.getLogger("live.router")

BOOK_ACCOUNTS = {"signal": "signals", "paper": "master_paper", "live": "master"}


class SignalExecution:
    """Signal mode fills. Entries fill at the live price when one is available
    (else the price the strategy asked for); stop/target exits fill at the
    level, exactly like the backtest."""

    def __init__(self, price_fn=None):
        self.price_fn = price_fn
        self._ids = itertools.count(1)
        self._r = {}

    def place_order(self, order):
        oid = f"SIG-{next(self._ids)}"
        px = None
        if order.get("intent") == "open" and self.price_fn is not None:
            px = self.price_fn(order["symbol"])
        if not px:
            px = float(order["price"])
        self._r[oid] = {"status": "filled", "price": float(px), "size": int(order["size"]),
                        "broker_status": "simulated", "order_ids": [oid]}
        return oid

    def get_order_details(self, oid):
        return self._r[oid]["status"]

    def get_executed_price(self, oid):
        return self._r[oid]["price"]

    def get_executed_size(self, oid):
        return self._r[oid]["size"]

    def get_result(self, oid):
        return self._r[oid]


class ExchangeExecution:
    """DeltaOrders plus one rule for closes: if the exchange is already flat
    (the bracket stop/target fired first), record that exit instead of
    sending a reduce-only order into nothing."""

    def __init__(self, delta_orders):
        self.orders = delta_orders
        self.client = delta_orders.client
        self._r = {}
        self._ids = itertools.count(1)

    def _last_fill_price(self, symbol):
        try:
            pid = self.client.get_product(symbol)["id"]
            fills = self.client.rest.fills(query={"product_ids": pid}, page_size=5).get("result") or []
            return float(fills[0]["price"]) if fills else None
        except Exception as e:
            log.warning("fills lookup failed: %s", e)
            return None

    def place_order(self, order):
        if order.get("intent") == "close":
            pos = self.client.get_position(order["symbol"])
            if int(pos.get("size") or 0) == 0:
                oid = f"BRK-{next(self._ids)}"
                px = self._last_fill_price(order["symbol"]) or float(order["price"])
                self._r[oid] = {"status": "filled", "price": px, "size": int(order["size"]),
                                "broker_status": "exchange_bracket", "order_ids": []}
                return oid
        return self.orders.place_order(order)

    def _get(self, oid):
        return self._r.get(oid) or self.orders.get_result(oid)

    def get_order_details(self, oid):
        return self._get(oid).get("status", "unknown")

    def get_executed_price(self, oid):
        return self._get(oid).get("price")

    def get_executed_size(self, oid):
        return self._get(oid).get("size", 0)

    def get_result(self, oid):
        return self._get(oid)


class StrategyGateway:
    def __init__(self, engine, strategy_id, books):
        self.engine = engine
        self.strategy_id = strategy_id
        self.books = books              # mode -> OrderManager

    def mode_holding(self, contract):
        for mode, om in self.books.items():
            if abs(om.open_size(contract)) > 0:
                return mode
        return None

    def process_order(self, order):
        e = self.engine
        contract = order.get("contract", order["symbol"])
        if order.get("intent", "open") == "close":
            mode = self.mode_holding(contract)
            if mode is None:
                return {"status": "rejected", "reason": f"no open position in {contract}"}
        else:
            mode = e.cfg.execution(self.strategy_id)
            if mode not in self.books:
                res = {"status": "rejected", "reason": f"execution '{mode}' has no Delta credentials configured"}
                e.record_reject(self.strategy_id, mode, order, res)
                return res
        om = self.books[mode]
        res = om.process_order(order)
        if res.get("status") == "filled":
            e.record_fill(self.strategy_id, mode, order, res, om)
        else:
            e.record_reject(self.strategy_id, mode, order, res)
        return res

    def open_positions(self):
        out = {}
        for mode, om in self.books.items():
            for c, size in om.open_positions().items():
                out[(mode, c)] = size
        return out
