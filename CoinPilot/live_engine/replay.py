"""Run a stored past day through the LIVE engine (signal mode, NullNotifier,
temporary store) -- a dry run of exactly what live would have done.

  python -m live_engine.run --replay 2026-09-25
"""

import tempfile
from pathlib import Path

import pandas as pd

from live_engine.broker_router import SignalExecution, StrategyGateway, BOOK_ACCOUNTS
from live_engine.engine import LiveEngine
from live_engine.notifier import NullNotifier
from live_engine.settings import LiveConfig
from live_engine.store import LiveStore
from live_engine.strategy_factory import build_strategy
from client_manager.loaders.account_risk_loader import MASTER_RISK_CONFIG_PATH, get_account_balance
from client_manager.runtime.strategy_runtime import build_limit_guard, build_order_manager_for
from shared.data_fetcher.history_loader import load_one_minute
from strategy_manager.symbol_context_manager import SymbolContextManager


class FixedClock:
    def __init__(self):
        self.t = None

    def now(self):
        return self.t


def replay_day(day, frames=None, risk_config_path=MASTER_RISK_CONFIG_PATH, strategies=None, cfg_overrides=None):
    day = pd.Timestamp(day, tz="UTC")
    cfg = LiveConfig(static=dict({"telegram_signals": True, "telegram_alerts": True}, **(cfg_overrides or {})))
    for sid in cfg.data["strategies"]:
        cfg.data["strategies"][sid]["execution"] = "signal"
    symbols = list(frames) if frames else cfg.get("symbols")
    frames = frames or {s: load_one_minute(s) for s in symbols}
    tmp = Path(tempfile.mkdtemp())
    store = LiveStore(tmp / "replay.db")
    clock = FixedClock()
    contexts = {s: SymbolContextManager(s) for s in symbols}
    for s in symbols:
        contexts[s].set_history(frames[s].loc[: day - pd.Timedelta(minutes=1)])
    engine = LiveEngine(cfg, store, NullNotifier(), contexts, clock=clock)
    guard = build_limit_guard("master", risk_config_path, day_fn=cfg.day_of)
    bal = get_account_balance("master", path=risk_config_path)
    for sid in strategies or cfg.enabled_strategies():
        om = build_order_manager_for("signals", sid, SignalExecution(), risk_config_path, get_balance_fn=lambda: bal,
                                     capital_allocation_state_path=tmp / "cap.json", limit_guard=guard,
                                     risk_account_id="master")
        gw = StrategyGateway(engine, sid, {"signal": om})
        engine.add_strategy(build_strategy(sid, gw, contexts), gw)
    for s in symbols:
        engine.catch_up(s)
    for s in symbols:
        day_bars = frames[s].loc[day: day + pd.Timedelta(days=1) - pd.Timedelta(minutes=1)]
        for ts, row in day_bars.iterrows():
            clock.t = (ts + pd.Timedelta(minutes=1, seconds=3)).to_pydatetime()
            engine.on_closed_bar(s, ts, row.to_dict(), live=True)
    return {"engine": engine, "store": store, "trades": store.trades_df(), "events": store.events(500)}
