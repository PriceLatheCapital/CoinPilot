"""Backtest side of the dashboard: saved runs from BacktestRunStore
(strategies_data/backtests). The latest run per (account, strategy) is shown."""

import pandas as pd

from dashboard.analytics import metrics
from shared.trade_manager.backtest_store import BacktestRunStore


class BacktestSource:
    anchor_today = None          # presets count back from the last day of data

    def __init__(self, store=None):
        self._store = store

    @property
    def store(self):
        return self._store or BacktestRunStore()

    @property
    def available(self):
        return bool(self.store.runs())

    @property
    def message(self):
        return None if self.available else ("No saved backtest runs yet. Run a backtest with "
                                            "run_backtest([...], data, save=True) and it shows up here.")

    def accounts(self):
        return self.store.accounts()

    def strategies(self, account):
        return self.store.strategies(account)

    def runs(self, account=None):
        return [{k: m.get(k) for k in ("account", "strategy", "run_period", "start", "end", "trades", "fills",
                                       "total_capital", "allocated_capital", "label", "generated_at")}
                for m in self.store.runs(account)]

    def date_bounds(self):
        latest = self.store.latest_runs()
        if not latest:
            return None, None
        return min(m["start"] for m in latest), max(m["end"] for m in latest)

    def fills(self, account, strategy=None):
        return self.store.fills(account, strategy)

    def capital(self, account):
        latest = self.store.latest_runs(account)
        total = next((m.get("total_capital") for m in latest if m.get("total_capital")), None)
        return {"total": total, "allocated": {m["strategy"]: m.get("allocated_capital") for m in latest
                                              if m.get("allocated_capital")}}

    def trades(self, account, strategy=None):
        closed, _ = metrics.closed_trades(self.fills(account, strategy))
        return closed
