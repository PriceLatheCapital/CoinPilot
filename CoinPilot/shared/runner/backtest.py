"""Backtest one or more strategies through the FULL live order path:
strategy -> OrderManager (PositionSizer -> RiskManager -> LimitGuard) ->
BacktestOrders. Same strategy class, same sizing, same exits as live.

    from shared.runner.backtest import run_backtest
    result = run_backtest(["ema_segment"], {"BTCUSD": one_minute_df})
    result["trades"]      # one row per fill (DataFrame)

    run_backtest([...], data, save=True)   # also saves the run for the dashboard's Backtest views
                                           # (strategies_data/backtests/<account>/<strategy>/<period>.parquet)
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
                 state_path=None, start=None, end=None, save=False, label=None, store=None, strategy_overrides=None):
    """strategy_overrides: {strategy_id: {symbol: {key: value}}} merged on top of the strategy's
    config for THIS run only (e.g. a notebook parameter cell). Saved with the run."""
    # backtests pin capital in a throwaway state file so they never touch live pins
    state_path = state_path or Path(tempfile.mkdtemp()) / "bt_capital_state.json"
    balance = get_account_balance(account_id, path=risk_config_path)
    account = AccountManager(init_cash=balance)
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
        strategies.append(build_strategy(sid, om, contexts, (strategy_overrides or {}).get(sid)))

    StrategyRunner(strategies, contexts).run(start, end)

    rows = []
    for s in strategies:
        for r in s.order_manager.get_trade_log():
            d = asdict(r)
            d.pop("analysis", None)
            rows.append(d)
    trades = pd.DataFrame(rows).sort_values("time") if rows else pd.DataFrame()
    out = {"trades": trades, "strategies": strategies, "account": account,
           "signals": {s.strategy_id: getattr(s, "signals", []) for s in strategies}}
    if save:
        out["saved"] = save_run(trades, strategies, account_id, balance, risk_config_path, label, store)
    return out


def save_run(trades, strategies, account_id, balance, risk_config_path, label=None, store=None):
    """Save a finished backtest with the capital figures and settings it used."""
    from client_manager.loaders.account_risk_loader import get_allocation_mode
    from live_engine.settings import load_live_config
    from shared.trade_manager.backtest_store import BacktestRunStore, to_fills

    mode, shared_pct = get_allocation_mode(account_id, path=risk_config_path)
    pool = balance * (shared_pct if mode == "shared" else 1.0)
    allocated, settings = {}, {}
    for s in strategies:
        rp = s.order_manager.risk_profile
        allocated[s.strategy_id] = rp.capital_allocation_pct * pool
        settings[s.strategy_id] = {"allocation_mode": mode, "shared_capital_pct": shared_pct,
                                   "risk": {k: v for k, v in vars(rp).items()},
                                   "strategy": {sym: dict(c or {}) for sym, c in (s.config or {}).items()}}
    if trades.empty:
        return []
    fills = to_fills(trades, account_id, get_contract_value, load_live_config().get("trading_day_reset_utc", "00:00"))
    return (store or BacktestRunStore()).save(account_id, fills, balance, allocated, settings, label)
