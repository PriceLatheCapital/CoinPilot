"""Backtest one or more strategies through the FULL live order path:
strategy -> OrderManager (PositionSizer -> RiskManager -> LimitGuard) ->
BacktestOrders. Same strategy class, same sizing, same exits as live.

    from shared.runner.backtest import run_backtest
    result = run_backtest(["ema_segment"], {"BTCUSD": one_minute_df})
    result["trades"]      # one row per fill (DataFrame)
"""

import tempfile
from dataclasses import asdict
from pathlib import Path

import pandas as pd

from brokers.backtester.account_manager import AccountManager
from brokers.backtester.backtest_orders import BacktestOrders
from client_manager.loaders.account_risk_loader import MASTER_RISK_CONFIG_PATH, get_account_balance
from client_manager.runtime.strategy_runtime import build_limit_guard, build_order_manager_for
from config_files.instrument_config import get_contract_value
from live_engine.strategy_factory import build_strategy
from shared.runner.strategy_runner import StrategyRunner
from strategy_manager.symbol_context_manager import SymbolContextManager


def run_backtest(strategy_ids, one_minute_by_symbol, account_id="master", risk_config_path=MASTER_RISK_CONFIG_PATH,
                 state_path=None, start=None, end=None):
    # backtests pin capital in a throwaway state file so they never touch live pins
    state_path = state_path or Path(tempfile.mkdtemp()) / "bt_capital_state.json"
    account = AccountManager(init_cash=get_account_balance(account_id, path=risk_config_path))
    broker = BacktestOrders(account, get_contract_value)
    guard = build_limit_guard(account_id, risk_config_path)

    contexts = {}
    for sym, df in one_minute_by_symbol.items():
        ctx = SymbolContextManager(sym)
        ctx.precompute(df)
        contexts[sym] = ctx

    strategies = []
    for sid in strategy_ids:
        om = build_order_manager_for(account_id, sid, broker, risk_config_path, get_balance_fn=account.get_cash_balance,
                                     capital_allocation_state_path=state_path, limit_guard=guard)
        strategies.append(build_strategy(sid, om, contexts))

    StrategyRunner(strategies, contexts).run(start, end)

    rows = []
    for s in strategies:
        for r in s.order_manager.get_trade_log():
            d = asdict(r)
            d.pop("analysis", None)
            rows.append(d)
    trades = pd.DataFrame(rows).sort_values("time") if rows else pd.DataFrame()
    return {"trades": trades, "strategies": strategies, "account": account,
            "signals": {s.strategy_id: getattr(s, "signals", []) for s in strategies}}
