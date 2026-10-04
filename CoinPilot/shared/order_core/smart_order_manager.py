"""Master -> clients copy. Places on master first, then on each enabled client
through that client's OWN OrderManager (clients size themselves). Closes are
copied as the FRACTION of master's position being closed, applied to each
client's own size. fixed_size entries are re-scaled per client, never copied
as an absolute size (TradePilot's known gap, fixed here)."""

import logging

log = logging.getLogger("smart_order_manager")


class SmartOrderManager:
    def __init__(self, master_om, client_configs=None, copy_to_clients=False):
        self.master_om = master_om
        self.client_configs = client_configs or {}
        self.copy_to_clients = copy_to_clients
        self.strategy_id = master_om.strategy_id

    def process_order(self, order):
        contract = order.get("contract", order["symbol"])
        intent = order.get("intent", "open")
        master_before = abs(self.master_om.open_size(contract))
        result = self.master_om.process_order(order)
        if result.get("status") != "filled" or not self.copy_to_clients:
            return result

        client_results = {}
        for cid, cfg in self.client_configs.items():
            if self.strategy_id not in cfg.enabled_strategies:
                continue
            om = cfg.client_order_manager
            o = dict(order)
            if intent == "close":
                if abs(om.open_size(contract)) <= 0 or master_before <= 0:
                    continue
                o["exit_fraction"] = min(1.0, float(result["size"]) / master_before)
            elif o.get("fixed_size") is not None:
                # re-size by the client's own risk instead of copying master's absolute size
                o.pop("fixed_size")
            try:
                client_results[cid] = om.process_order(o)
            except Exception as e:
                log.exception("client %s copy failed", cid)
                client_results[cid] = {"status": "error", "reason": str(e)}
        result["clients"] = client_results
        return result

    def __getattr__(self, name):
        return getattr(self.master_om, name)
