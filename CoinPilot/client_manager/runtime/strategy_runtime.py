"""Multi-strategy runtime wiring. ONE broker connection per account (master,
each client), ONE LimitGuard + PositionLedger per account, and a separate
OrderManager per (account, strategy) on top -- so every strategy of an
account sees the same cash and the same open positions."""

from client_manager.client_config import ClientAccountConfig
from client_manager.loaders.account_risk_loader import (
    CLIENT_RISK_CONFIG_PATH, MASTER_RISK_CONFIG_PATH, get_account_balance, get_allocation_mode,
    get_enabled_strategies, load_account_limits, load_risk_profile,
)
from client_manager.runtime.client_broker_builder import build_enabled_client_brokers
from client_manager.runtime.master_broker_builder import build_master_broker
from config_files.instrument_config import get_contract_value
from config_files.project_config import CAPITAL_ALLOCATION_STATE_PATH
from shared.order_core.order_manager_plus import OrderManager
from shared.order_core.smart_order_manager import SmartOrderManager
from shared.risk_core.capital_allocation import CapitalAllocationManager
from shared.risk_core.limit_guard import LimitGuard
from shared.risk_core.position_ledger import PositionLedger
from shared.risk_core.position_sizer import PositionSizer
from shared.risk_core.risk_manager import RiskManager
from shared.risk_core.shared_capital_pool import SharedCapitalPool


def build_limit_guard(account_id, risk_config_path, contract_value_fn=get_contract_value, day_fn=None,
                      starting_capital_fn=None):
    return LimitGuard(
        ledger=PositionLedger(contract_value_fn, day_fn=day_fn),
        account_limits=load_account_limits(account_id, path=risk_config_path),
        starting_capital_fn=starting_capital_fn or (lambda: get_account_balance(account_id, path=risk_config_path)),
        contract_value_fn=contract_value_fn,
    )


def build_order_manager_for(account_id, strategy_id, broker_order, risk_config_path, get_balance_fn=None,
                            capital_allocation_state_path=None, limit_guard=None,
                            contract_value_fn=get_contract_value, risk_account_id=None):
    """risk_account_id: whose risk entry to use (e.g. 'master' for the
    'master_paper' / 'signals' books, which size like master)."""
    risk_id = risk_account_id or account_id
    state_path = capital_allocation_state_path or CAPITAL_ALLOCATION_STATE_PATH
    profile = load_risk_profile(risk_id, strategy_id, path=risk_config_path)
    if limit_guard is None:
        limit_guard = build_limit_guard(risk_id, risk_config_path, contract_value_fn)
    account_cap = limit_guard.account_limits.max_risk_per_trade_abs
    if account_cap is not None:
        own = profile.max_risk_per_trade_abs
        profile.max_risk_per_trade_abs = account_cap if own is None else min(own, account_cap)

    if get_balance_fn is None:
        bal = get_account_balance(risk_id, path=risk_config_path)
        get_balance_fn = lambda: bal

    risk_mgr = RiskManager(get_balance_fn=get_balance_fn, get_contract_value_fn=contract_value_fn)
    cam = CapitalAllocationManager(state_path)
    mode, shared_pct = get_allocation_mode(risk_id, path=risk_config_path)
    pool = SharedCapitalPool(account_id, shared_pct, cam, limit_guard.ledger) if mode == "shared" else None
    sizer = PositionSizer(risk_mgr, cam, shared_pool=pool)
    om = OrderManager(broker_order, risk_mgr, account_id, strategy_id, profile, position_sizer=sizer,
                      limit_guard=limit_guard, contract_value_fn=contract_value_fn)
    return om


def build_multi_strategy_runtime(strategy_ids, capital_allocation_state_path=None, force_broker=None,
                                 copy_to_clients=False):
    active, master_client, master_broker_order = build_master_broker(force_broker=force_broker)
    is_backtest = active == "BackTester"
    master_balance_fn = master_client.get_cash_balance

    client_brokers = {}
    for sid in strategy_ids:
        for cid, pair in build_enabled_client_brokers(sid, is_backtest=is_backtest).items():
            client_brokers.setdefault(cid, pair)

    guards = {"master": build_limit_guard("master", MASTER_RISK_CONFIG_PATH)}
    for cid in client_brokers:
        guards[cid] = build_limit_guard(cid, CLIENT_RISK_CONFIG_PATH)

    strategies = {}
    for sid in strategy_ids:
        master_om = build_order_manager_for("master", sid, master_broker_order, MASTER_RISK_CONFIG_PATH,
                                            get_balance_fn=master_balance_fn,
                                            capital_allocation_state_path=capital_allocation_state_path,
                                            limit_guard=guards["master"])
        client_configs = {}
        for cid, (cobj, cbo) in client_brokers.items():
            if sid not in get_enabled_strategies(cid, path=CLIENT_RISK_CONFIG_PATH):
                continue
            com = build_order_manager_for(cid, sid, cbo, CLIENT_RISK_CONFIG_PATH, get_balance_fn=cobj.get_cash_balance,
                                          capital_allocation_state_path=capital_allocation_state_path,
                                          limit_guard=guards[cid])
            client_configs[cid] = ClientAccountConfig(cid, com, enabled_strategies=[sid])
        strategies[sid] = {"order_manager": SmartOrderManager(master_om, client_configs, copy_to_clients),
                           "master_om": master_om, "client_configs": client_configs}
    return {"strategies": strategies, "active_broker": active, "master_client_obj": master_client}
