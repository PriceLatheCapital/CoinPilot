"""Per-symbol contract constants: the single source of truth for the
backtest, and the fallback for live when Delta's /products call fails.

Live always prefers the values Delta returns for the product
(brokers/delta/delta_client.py) and logs a warning if they differ from here.

contract_value = underlying units per contract (Delta's lot size).
Verify against https://www.delta.exchange/app/products before trading a new symbol.
"""

INSTRUMENTS = {
    "BTCUSD": {"contract_value": 0.001, "tick_size": 0.5, "min_order_size": 1, "settling_asset": "USD"},
    "ETHUSD": {"contract_value": 0.01, "tick_size": 0.05, "min_order_size": 1, "settling_asset": "USD"},
}


def get_instrument(symbol):
    if symbol not in INSTRUMENTS:
        raise KeyError(f"'{symbol}' is not in config_files/instrument_config.py")
    return INSTRUMENTS[symbol]


def get_contract_value(symbol):
    return float(get_instrument(symbol)["contract_value"])


def get_tick_size(symbol):
    return float(get_instrument(symbol)["tick_size"])


def round_to_tick(price, tick_size):
    return round(round(float(price) / tick_size) * tick_size, 10)
