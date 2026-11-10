"""BaseStrategy: what every strategy has in common, identical in backtest and live.

A strategy only ever:
  - reads closed bars from its SymbolContextManager(s)
  - emits plain order dicts through send_order() -> order_manager.process_order()
It never knows the broker, the account, or whether a fill is real.

The engine (backtest runner or live engine) calls, for every closed 1m bar M:
  1. on_minute(symbol, M)   -- exits + armed entries on bar M
  2. on_bar(symbol, tf, M)  -- when M closes a bar of the strategy's timeframe
"""

import logging


class BaseStrategy:
    timeframe = "15m"

    def __init__(self, strategy_id, order_manager_obj, context_managers, config):
        self.strategy_id = strategy_id
        self.order_manager = order_manager_obj
        self.ctx = context_managers            # symbol -> SymbolContextManager
        self.config = config
        self.positions = {}                    # symbol -> open position dict
        self.suppress_orders = False           # True while replaying history after a restart
        self.blocked_reason = None             # set by the live engine (pause / manual close)
        self.events = []                       # (time, kind, message, data) for the engine to publish
        self.log = logging.getLogger(f"strategy.{strategy_id}")

    def symbols(self):
        return list(self.ctx)

    def symbol_config(self, symbol):
        return self.config[symbol]

    def note(self, when, kind, message, **data):
        self.events.append((when, kind, message, data))
        self.log.info("%s %s: %s", when, kind, message)

    def drain_events(self):
        ev, self.events = self.events, []
        return ev

    # ---- engine hooks ----
    def on_minute(self, symbol, minute):
        raise NotImplementedError

    def on_bar(self, symbol, tf, minute):
        raise NotImplementedError

    # ---- orders ----
    def send_order(self, order):
        order.setdefault("strategy_id", self.strategy_id)
        order.setdefault("contract", order["symbol"])
        if self.suppress_orders:
            return {"status": "suppressed"}
        if order.get("intent", "open") == "open" and self.blocked_reason:
            self.note(order.get("bar_time"), "entry_blocked", self.blocked_reason, order=order)
            return {"status": "blocked", "reason": self.blocked_reason}
        result = self.order_manager.process_order(order)
        self.on_order_filled(order, result)
        return result

    def on_order_filled(self, order, result):
        """Keep the strategy's own position state in step with real fills."""
        symbol = order["symbol"]
        if result.get("status") != "filled":
            self.note(order.get("bar_time"), "order_rejected", result.get("reason", "rejected"), order=order)
            return
        if order.get("intent", "open") == "open":
            self.positions[symbol] = {
                "side": "Long" if order["side"] == "BUY" else "Short",
                "entry_price": result["fill_price"], "entry_time": result["time"],
                "size": result["size"], "sl": order.get("sl"), "tp": order.get("tp"),
                "signal_id": (order.get("analysis") or {}).get("signal_id"),
            }
        else:
            pos = self.positions.get(symbol)
            left = (pos or {}).get("size", 0) - result.get("size", 0)
            if pos is not None and float(order.get("exit_fraction", 1.0)) < 1 and left > 0:
                pos["size"] = left          # partial close: the rest stays open
            else:
                self.positions.pop(symbol, None)
