class ClientAccountConfig:
    """One copy-trade client and the OrderManager that sizes its own orders."""

    def __init__(self, client_id, client_order_manager, enabled_strategies=None, live=False):
        self.client_id = client_id
        self.client_order_manager = client_order_manager
        self.enabled_strategies = enabled_strategies or []
        self.live = live
