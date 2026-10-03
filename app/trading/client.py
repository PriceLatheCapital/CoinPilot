from delta_rest_client import DeltaRestClient


BASE_URLS = {
    "india_testnet": "https://cdn-ind.testnet.deltaex.org",
    "india_live": "https://api.india.delta.exchange",
    "global_testnet": "https://testnet-api.delta.exchange",
    "global_live": "https://api.delta.exchange",
}


def base_url_for(environment: str) -> str:
    try:
        return BASE_URLS[environment]
    except KeyError:
        raise ValueError(
            f"Unknown DELTA_ENVIRONMENT '{environment}'. "
            f"Expected one of: {sorted(BASE_URLS)}"
        )


class DeltaTradingClient:
    """Thin wrapper around DeltaRestClient adding symbol/asset lookups."""

    def __init__(
        self,
        environment: str,
        api_key: str,
        api_secret: str,
        raise_for_status: bool = True,
    ):
        self.rest = DeltaRestClient(
            base_url=base_url_for(environment),
            api_key=api_key,
            api_secret=api_secret,
            raise_for_status=raise_for_status,
        )
        self._product_cache: dict[str, dict] = {}
        self._asset_id_cache: dict[str, int] = {}

    def get_product(self, symbol: str) -> dict:
        if symbol not in self._product_cache:
            self._product_cache[symbol] = self.rest.get_product(symbol)
        return self._product_cache[symbol]

    def get_available_balance(self, asset_symbol: str) -> float:
        asset_id = self._asset_id(asset_symbol)
        balance = self.rest.get_balances(asset_id)
        if balance is None:
            return 0.0
        return float(balance.get("available_balance", balance.get("balance", 0)))

    def _asset_id(self, asset_symbol: str) -> int:
        if asset_symbol not in self._asset_id_cache:
            assets = self.rest.get_assets()
            match = next(
                (asset for asset in assets if asset["symbol"] == asset_symbol),
                None,
            )
            if match is None:
                raise ValueError(f"Unknown asset symbol '{asset_symbol}'")
            self._asset_id_cache[asset_symbol] = match["id"]
        return self._asset_id_cache[asset_symbol]

    def set_leverage(self, product_id: int, leverage: int) -> None:
        self.rest.set_leverage(product_id, leverage)

    def place_bracket_order(self, bracket_order: dict) -> dict:
        return self.rest.place_bracket_order(bracket_order)
