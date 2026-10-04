"""Delta Exchange account connection: auth, balances, positions, products.

Wraps the existing DeltaTradingClient logic from the old app/trading/client.py
(same base URLs, same delta-rest-client calls) behind the broker interface
the rest of the project uses. Testnet and production are the same code with
a different base URL; the environment is logged loudly on connect so keys
are never mixed up.
"""

import logging

from delta_rest_client import DeltaRestClient

from config_files.instrument_config import get_instrument

log = logging.getLogger("broker.delta")

# Same URLs the existing bot used (app/trading/client.py). Verify against
# https://docs.delta.exchange if Delta announces a change.
BASE_URLS = {
    "india_testnet": "https://cdn-ind.testnet.deltaex.org",
    "india_live": "https://api.india.delta.exchange",
    "global_testnet": "https://testnet-api.delta.exchange",
    "global_live": "https://api.delta.exchange",
}

BROKER_ENVIRONMENTS = {
    "DeltaTestnet": "india_testnet",
    "DeltaProduction": "india_live",
}


def base_url_for(environment):
    try:
        return BASE_URLS[environment]
    except KeyError:
        raise ValueError(f"Unknown Delta environment '{environment}'. Expected one of: {sorted(BASE_URLS)}")


class DeltaClient:
    def __init__(self, broker_name, credentials, raise_for_status=True):
        if broker_name not in BROKER_ENVIRONMENTS:
            raise ValueError(f"broker must be one of {list(BROKER_ENVIRONMENTS)}, got {broker_name!r}")
        self.broker_name = broker_name
        self.environment = BROKER_ENVIRONMENTS[broker_name]
        self.is_testnet = "testnet" in self.environment
        self.base_url = base_url_for(self.environment)
        self.rest = DeltaRestClient(
            base_url=self.base_url,
            api_key=credentials.get("api_key"),
            api_secret=credentials.get("api_secret"),
            raise_for_status=raise_for_status,
        )
        self._product_cache = {}
        self._asset_id_cache = {}
        log.warning("Delta client: %s (%s) %s", broker_name, "TESTNET" if self.is_testnet else "PRODUCTION", self.base_url)

    @property
    def env_label(self):
        return "TESTNET" if self.is_testnet else "PRODUCTION"

    # ---- products ----
    def get_product(self, symbol):
        if symbol not in self._product_cache:
            p = self.rest.get_product(symbol)
            self._product_cache[symbol] = p
            try:
                local = get_instrument(symbol)
                if abs(float(p["contract_value"]) - float(local["contract_value"])) > 1e-12:
                    log.warning("%s contract_value: Delta %s vs instrument_config %s -- using Delta's",
                                symbol, p["contract_value"], local["contract_value"])
            except KeyError:
                log.warning("%s missing from instrument_config.py", symbol)
        return self._product_cache[symbol]

    def contract_value(self, symbol):
        try:
            return float(self.get_product(symbol)["contract_value"])
        except Exception:
            return float(get_instrument(symbol)["contract_value"])

    def get_products(self, symbols):
        return {s: self.get_product(s) for s in symbols}

    # ---- balances ----
    def _asset_id(self, asset_symbol):
        if asset_symbol not in self._asset_id_cache:
            match = next((a for a in self.rest.get_assets() if a["symbol"] == asset_symbol), None)
            if match is None:
                raise ValueError(f"Unknown asset symbol '{asset_symbol}'")
            self._asset_id_cache[asset_symbol] = match["id"]
        return self._asset_id_cache[asset_symbol]

    def get_available_balance(self, asset_symbol="USD"):
        balance = self.rest.get_balances(self._asset_id(asset_symbol))
        if balance is None:
            return 0.0
        return float(balance.get("available_balance", balance.get("balance", 0)))

    def get_cash_balance(self, asset_symbol="USD"):
        """Available margin balance in the settlement currency."""
        return self.get_available_balance(asset_symbol)

    def get_wallets(self):
        return self.rest.get_all_wallet_balances()

    # ---- positions / orders ----
    def get_position(self, symbol):
        """{'size': signed contracts, 'entry_price', 'liquidation_price', 'margin', ...} or size 0."""
        pid = self.get_product(symbol)["id"]
        pos = self.rest.get_margined_position(pid) or {}
        return pos if pos else {"size": 0}

    def get_positions(self):
        resp = self.rest.request("GET", "/v2/positions/margined", auth=True)
        data = resp.json()
        return data.get("result", []) if data.get("success") else []

    def get_open_orders(self, symbol=None):
        query = {"product_ids": self.get_product(symbol)["id"], "states": "open,pending"} if symbol else {"states": "open,pending"}
        return self.rest.get_live_orders(query=query)

    def set_leverage(self, symbol, leverage):
        pid = self.get_product(symbol)["id"]
        return self.rest.set_leverage(pid, int(leverage))
