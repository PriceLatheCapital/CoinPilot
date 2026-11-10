"""Live side of the dashboard: live_data/live.db (the engine writes; this only
reads and queues commands). Accounts are the engine's books:

  signals       signal mode, simulated fills (no orders)
  master_paper  Delta TESTNET orders
  master        Delta PRODUCTION orders
"""

import datetime as dt
import os
from pathlib import Path

import pandas as pd

from config_files.instrument_config import get_contract_value
from config_files.project_config import LIVE_CAPITAL_STATE_PATH, LIVE_DB_PATH
from dashboard.analytics import metrics
from dashboard.capital import live_capital
from live_engine.broker_router import BOOK_ACCOUNTS
from live_engine.settings import LiveConfig, trading_day
from live_engine.store import LiveStore
from shared.utils.state_manager import load_json

HEARTBEAT_STALE_SEC = 30
MODES = tuple(BOOK_ACCOUNTS)
ACCOUNT_ORDER = list(BOOK_ACCOUNTS.values())


def db_path():
    return Path(os.environ.get("COINPILOT_LIVE_DB", LIVE_DB_PATH))


def capital_state_path():
    return Path(os.environ.get("COINPILOT_LIVE_CAPITAL_STATE", LIVE_CAPITAL_STATE_PATH))


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _contract_value(symbol):
    try:
        return get_contract_value(symbol)
    except Exception:
        return None


class LiveSource:
    def __init__(self, path=None, cfg=None):
        self.path = Path(path) if path else db_path()
        self.cfg = cfg or LiveConfig()
        self._store = None

    @property
    def available(self):
        return self.path.exists()

    @property
    def message(self):
        return None if self.available else "The live engine has not written anything yet. Start it with run_live.bat."

    @property
    def store(self):
        if self._store is None:
            self._store = LiveStore(self.path)
        return self._store

    @property
    def anchor_today(self):
        return trading_day(dt.datetime.now(dt.timezone.utc), self.cfg.get("trading_day_reset_utc", "00:00"))

    # ---------------------------------------------------------------- source interface
    def _distinct(self, col, where="", args=()):
        if not self.available:
            return []
        with self.store._conn() as c:
            return [r[0] for r in c.execute(f"SELECT DISTINCT {col} FROM trades {where} ORDER BY 1", args)]

    def accounts(self):
        acc = self._distinct("account")
        return sorted(acc, key=lambda a: (ACCOUNT_ORDER.index(a) if a in ACCOUNT_ORDER else 99, a))

    def strategies(self, account):
        return self._distinct("strategy_id", "WHERE account = ?", (account,))

    def runs(self, account=None):
        return []

    def date_bounds(self):
        if not self.available:
            return None, None
        with self.store._conn() as c:
            r = c.execute("SELECT MIN(trade_date), MAX(trade_date) FROM trades").fetchone()
        return r[0], r[1]

    def fills(self, account=None, strategy=None):
        if not self.available:
            return pd.DataFrame()
        df = self.store.trades_df(account=account)
        if not df.empty and strategy and strategy != "all":
            df = df[df["strategy_id"] == strategy]
        return df

    def capital(self, account):
        return live_capital(account, capital_state_path())

    def trades(self, account, strategy=None):
        closed, _ = metrics.closed_trades(self.fills(account, strategy))
        return closed

    # ---------------------------------------------------------------- status
    def heartbeat(self):
        got = self.store.get_with_ts("status") if self.available else None
        if got is None:
            return {"running": False, "age_sec": None, "stale": True}
        snap, _ = got
        try:
            age = (dt.datetime.now(dt.timezone.utc) - pd.Timestamp(snap["heartbeat"]).to_pydatetime()).total_seconds()
        except Exception:
            age = None
        running = bool(snap.get("running")) and age is not None and age <= HEARTBEAT_STALE_SEC
        return {"running": running, "age_sec": age, "stale": not running, "heartbeat": snap.get("heartbeat")}

    def status(self):
        cfg = self.cfg.data
        hb = self.heartbeat()
        snap = (self.store.get("status") or {}) if self.available else {}
        ltp = snap.get("ltp") or {}
        today = str(self.anchor_today)
        fills_today = self.store.trades(trade_date=today) if self.available else []
        for f in fills_today:
            f.pop("analysis", None)
        closed, _ = metrics.closed_trades(pd.DataFrame(fills_today)) if fills_today else (pd.DataFrame(), [])
        per_strategy = {}
        for f in fills_today:
            if f["status"] == "filled" and f["intent"] == "open":
                per_strategy.setdefault(f["strategy_id"], {"entries": 0, "realised": 0.0})["entries"] += 1
        for _, t in (closed.iterrows() if not closed.empty else []):
            per_strategy.setdefault(t["strategy"], {"entries": 0, "realised": 0.0})["realised"] += float(t["net_pnl"])
        events = self.store.events(80) if self.available else []
        errors_today = [e for e in events if e["level"] == "error" and str(e["ts"])[:10] == today]
        positions = [dict(p, account=p.get("account") or BOOK_ACCOUNTS.get(p.get("mode"))) for p in snap.get("positions") or []]
        return {
            "available": self.available, "message": self.message,
            "engine": hb,
            "trading_day": snap.get("trading_day") or today,
            "last_bar": snap.get("last_bar") or {},
            "feed_age_sec": snap.get("feed_age_sec"),
            "feed_stale_sec": cfg.get("feed_stale_alert_sec", 150),
            "environments": snap.get("environments") or {},
            "ltp": ltp,
            "config": {k: cfg.get(k) for k in ("strategies", "symbols", "telegram_signals", "telegram_alerts",
                                               "sizing_capital_override", "flatten_time_utc", "trading_day_reset_utc")},
            "running_strategies": snap.get("strategies") or {},
            "today_by_strategy": per_strategy,
            "errors_today": len(errors_today),
            "accounts": self.accounts_snapshot(snap),
            "positions": positions,
            "manual_positions": self.manual_positions(snap.get("manual_positions") or {}, ltp),
            "fills_today": fills_today[-60:][::-1],
            "events": events,
            "commands": self.store.commands(20) if self.available else [],
        }

    def accounts_snapshot(self, snap):
        """One card per book: what sizing sees, the pinned pool, Delta's wallet, open margin/uPnL."""
        pools = load_json(capital_state_path(), {})
        positions = snap.get("positions") or []
        books = snap.get("accounts") or {}
        modes = sorted(set(books) | {p.get("mode") for p in positions if p.get("mode")} | {"signal"},
                       key=MODES.index)
        out = []
        for mode in modes:
            acc = BOOK_ACCOUNTS[mode]
            row = dict(books.get(mode) or {"account": acc, "mode": mode, "currency": "USD"})
            pool = pools.get(f"{acc}__shared_pool__allocated_capital")
            if pool:
                row["pinned_pool"] = {k: pool.get(k) for k in ("value", "pct_of_balance", "balance_at_set", "set_at")}
            mine = [p for p in positions if p.get("mode") == mode]
            row["open_positions"] = len(mine)
            row["margin_used"] = sum(_num(p.get("margin_used")) or 0 for p in mine)
            row["notional"] = sum(_num(p.get("notional")) or 0 for p in mine)
            row["unrealised_pnl"] = sum(_num(p.get("unrealised_pnl")) or 0 for p in mine)
            out.append(row)
        return out

    @staticmethod
    def manual_positions(raw, ltp):
        """Delta positions the bot does not own (opened by hand on the exchange). Read-only."""
        out = []
        for mode, rows in (raw or {}).items():
            for p in rows or []:
                sym = p.get("product_symbol") or (p.get("product") or {}).get("symbol")
                size = _num(p.get("size")) or 0
                entry = _num(p.get("entry_price"))
                mark = _num(p.get("mark_price")) or _num(ltp.get(sym))
                cv = _num((p.get("product") or {}).get("contract_value")) or _contract_value(sym)
                upnl = (mark - entry) * size * cv if (mark and entry and cv) else None
                out.append({"mode": mode, "account": BOOK_ACCOUNTS.get(mode), "symbol": sym, "size": size,
                            "side": "Long" if size > 0 else "Short", "entry_price": entry, "mark_price": mark,
                            "margin": _num(p.get("margin")), "liquidation_price": _num(p.get("liquidation_price")),
                            "realized_pnl": _num(p.get("realized_pnl")), "realized_funding": _num(p.get("realized_funding")),
                            "unrealised_pnl": upnl, "notional": abs(size) * (mark or entry or 0) * (cv or 0) or None})
        return out
