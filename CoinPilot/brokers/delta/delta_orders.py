"""Real orders on Delta (testnet for paper, production for live).

Entries are MARKET orders with the stop-loss and take-profit attached as a
bracket on the same /v2/orders call, so the exchange enforces the stop even
if the engine dies. Closes are reduce-only MARKET orders.

Note on the old bot: app/trading/executor.py sent the whole entry payload
(side/size/order_type + SL/TP) to /v2/orders/bracket. That endpoint attaches
SL/TP to an EXISTING position; it does not open one. Verify on testnet with
`python -m live_engine.run --check --test-order` before any live use.
"""

import logging
import time
import uuid

from delta_rest_client import round_by_tick_size

log = logging.getLogger("broker.delta.orders")


class DeltaOrders:
    def __init__(self, client, max_contracts_per_order=1000, fill_timeout=15):
        self.client = client
        self.max_contracts = max(1, int(max_contracts_per_order))
        self.timeout = fill_timeout
        self._results = {}
        self._leverage_set = {}

    def _ensure_leverage(self, symbol, leverage):
        if self._leverage_set.get(symbol) != int(leverage):
            self.client.set_leverage(symbol, leverage)
            self._leverage_set[symbol] = int(leverage)

    def _wait(self, order_id):
        end = time.time() + self.timeout
        last = {}
        while time.time() < end:
            try:
                last = self.client.rest.get_order_by_id(order_id) or {}
            except Exception as e:
                log.warning("order %s lookup failed: %s", order_id, e)
            state = str(last.get("state", "")).lower()
            if state in ("closed", "cancelled", "rejected"):
                break
            time.sleep(0.4)
        size = int(last.get("size") or 0)
        unfilled = int(last.get("unfilled_size") or 0)
        filled = max(size - unfilled, 0)
        avg = last.get("average_fill_price")
        return str(last.get("state", "timeout")), (float(avg) if avg else None), filled, last

    def place_order(self, order):
        symbol = order["symbol"]
        product = self.client.get_product(symbol)
        tick = float(product["tick_size"])
        side = "buy" if order["side"].upper() == "BUY" else "sell"
        intent = order.get("intent", "open")
        size = int(order["size"])
        oid = f"CP-{uuid.uuid4().hex[:10]}"

        if intent == "open":
            if size > self.max_contracts:
                log.warning("%s entry %s contracts capped to max_contracts_per_order %s", symbol, size, self.max_contracts)
                size = self.max_contracts
            self._ensure_leverage(symbol, order.get("leverage", 1))
            payload = {
                "product_id": product["id"], "size": size, "side": side, "order_type": "market_order",
                "client_order_id": oid,
                "bracket_stop_trigger_method": "last_traded_price",
            }
            if order.get("sl") is not None:
                payload["bracket_stop_loss_price"] = str(round_by_tick_size(float(order["sl"]), tick))
            if order.get("tp") is not None:
                payload["bracket_take_profit_price"] = str(round_by_tick_size(float(order["tp"]), tick))
            pieces = [payload]
        else:
            pieces = []
            left = size
            while left > 0:
                n = min(left, self.max_contracts)
                pieces.append({"product_id": product["id"], "size": n, "side": side, "order_type": "market_order",
                               "reduce_only": "true", "client_order_id": f"{oid}-{len(pieces)}"})
                left -= n

        filled, notional, ids, states, problems = 0, 0.0, [], [], []
        for p in pieces:
            try:
                resp = self.client.rest.create_order(p)
            except Exception as e:
                problems.append(str(e))
                break
            ex_id = resp.get("id")
            ids.append(str(ex_id))
            state, avg, fq, _ = self._wait(ex_id)
            states.append(state)
            if fq and avg:
                filled += fq
                notional += fq * avg
            if state != "closed" or fq < p["size"]:
                problems.append(f"{ex_id}: {state}, filled {fq}/{p['size']}")
                break
        self._results[oid] = {
            "status": "filled" if filled > 0 else "rejected",
            "price": (notional / filled) if filled else None,
            "size": filled, "order_ids": ids, "broker_status": ",".join(states) or "not placed",
            "message": "; ".join(problems),
        }
        return oid

    def get_order_details(self, order_id):
        return self._results.get(order_id, {}).get("status", "unknown")

    def get_executed_price(self, order_id):
        return self._results.get(order_id, {}).get("price")

    def get_executed_size(self, order_id):
        return self._results.get(order_id, {}).get("size", 0)

    def get_result(self, order_id):
        return self._results.get(order_id, {})

    def cancel_order(self, symbol, exchange_order_id):
        return self.client.rest.cancel_order(self.client.get_product(symbol)["id"], exchange_order_id)

    def modify_order(self, *args, **kwargs):
        raise NotImplementedError("modify_order is not used by any strategy yet")
