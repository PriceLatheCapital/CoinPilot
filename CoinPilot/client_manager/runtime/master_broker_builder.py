"""Builds master's broker connection from master_credentials.json's
`active_broker` (DeltaTestnet / DeltaProduction / BackTester). Switching is
a one-line edit to that file, never code."""

from brokers.backtester.account_manager import AccountManager
from brokers.backtester.backtest_orders import BacktestOrders
from brokers.delta.delta_client import DeltaClient
from brokers.delta.delta_orders import DeltaOrders
from client_manager.loaders.account_credentials_loader import load_master_broker_credentials
from client_manager.loaders.account_risk_loader import MASTER_RISK_CONFIG_PATH, get_account_balance
from config_files.instrument_config import get_contract_value


def build_broker(broker_name, credentials, account_id, risk_config_path, max_contracts=1000, fill_timeout=15):
    """(client_obj, broker_order) for any account."""
    if broker_name == "BackTester":
        client = AccountManager(init_cash=get_account_balance(account_id, path=risk_config_path))
        return client, BacktestOrders(client, get_contract_value)
    client = DeltaClient(broker_name, credentials)
    return client, DeltaOrders(client, max_contracts_per_order=max_contracts, fill_timeout=fill_timeout)


def build_master_broker(force_broker=None, max_contracts=1000, fill_timeout=15):
    active, creds = load_master_broker_credentials()
    if force_broker is not None:
        active = force_broker
        if force_broker != "BackTester":
            from client_manager.loaders.account_credentials_loader import load_master_broker_options
            creds = load_master_broker_options().get(force_broker, {})
    client, broker_order = build_broker(active, creds, "master", MASTER_RISK_CONFIG_PATH, max_contracts, fill_timeout)
    return active, client, broker_order
