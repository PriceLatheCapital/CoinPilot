"""One broker connection per enabled client (built once, reused by every strategy)."""

import logging

from client_manager.loaders.account_credentials_loader import CLIENT_CREDENTIALS_PATH, load_account_credentials
from client_manager.loaders.account_risk_loader import CLIENT_RISK_CONFIG_PATH, get_enabled_strategies
from client_manager.runtime.master_broker_builder import build_broker
from shared.utils.state_manager import load_json

log = logging.getLogger("client_broker_builder")


def build_enabled_client_brokers(strategy_id, is_backtest=False):
    """{client_id: (client_obj, broker_order)} for clients that enable strategy_id."""
    out = {}
    for client_id in load_json(CLIENT_CREDENTIALS_PATH, {}):
        try:
            if strategy_id not in get_enabled_strategies(client_id, path=CLIENT_RISK_CONFIG_PATH):
                continue
            entry = load_account_credentials(client_id)
            broker = "BackTester" if is_backtest else entry["broker"]
            out[client_id] = build_broker(broker, entry.get("broker_credentials", {}), client_id, CLIENT_RISK_CONFIG_PATH)
        except (KeyError, FileNotFoundError) as e:
            log.warning("client %s skipped: %s", client_id, e)
    return out
