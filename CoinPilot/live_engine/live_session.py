"""One live session: process start -> stop. Crypto runs 24/7, so a "session"
is the process lifetime with a daily rollover at trading_day_reset_utc.

Startup: logging -> store/notifier -> Delta connections (paper/live, only if
keys exist) -> history (existing candle pipeline) -> strategies -> replay
history with orders suppressed -> restore + reconcile open positions -> loop.
"""

import datetime as dt
import logging
import sys
import time

import pandas as pd

from client_manager.loaders.account_credentials_loader import load_master_broker_options
from client_manager.loaders.account_risk_loader import MASTER_RISK_CONFIG_PATH, get_account_balance
from client_manager.runtime.strategy_runtime import build_limit_guard, build_order_manager_for
from config_files.project_config import LIVE_CAPITAL_STATE_PATH, LIVE_DB_PATH, LOGS_DIR
from live_engine import messages
from live_engine.broker_router import BOOK_ACCOUNTS, ExchangeExecution, SignalExecution, StrategyGateway
from live_engine.clock import RealClock
from live_engine.engine import LiveEngine
from live_engine.market_data import DeltaCandleFeed
from live_engine.notifier import build_notifier
from live_engine.settings import LiveConfig
from live_engine.store import LiveStore
from live_engine.strategy_factory import build_strategy
from shared.risk_core.capital_allocation import CapitalAllocationManager
from strategy_manager.symbol_context_manager import SymbolContextManager

log = logging.getLogger("live.session")
BOOK_BROKERS = {"paper": "DeltaTestnet", "live": "DeltaProduction"}
# Delta wallet fields shown on the dashboard (no ids, no user data)
WALLET_KEYS = ("asset_symbol", "balance", "available_balance", "position_margin", "order_margin",
               "blocked_margin", "commission", "unrealized_pnl")


def setup_logging():
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers.clear()
    fh = logging.FileHandler(LOGS_DIR / f"live_{dt.datetime.now(dt.timezone.utc):%Y-%m-%d}.log", encoding="utf-8")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    root.addHandler(fh)
    root.addHandler(sh)
    for noisy in ("urllib3", "requests"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def build_exchange_clients(cfg):
    """mode -> (DeltaClient, DeltaOrders) for every environment master has keys for."""
    from brokers.delta.delta_client import DeltaClient
    from brokers.delta.delta_orders import DeltaOrders
    out = {}
    options = load_master_broker_options()
    for mode, broker in BOOK_BROKERS.items():
        creds = options.get(broker) or {}
        if not creds.get("api_key") or "replace-me" in str(creds.get("api_key")):
            continue
        client = DeltaClient(broker, creds)
        out[mode] = (client, DeltaOrders(client, cfg.get("max_contracts_per_order", 1000),
                                         cfg.get("order_fill_timeout_sec", 15)))
    return out


class LiveSession:
    def __init__(self, cfg=None, store=None, notifier=None, clock=None, feed=None, exchange=None):
        self.cfg = cfg or LiveConfig()
        self.store = store or LiveStore(LIVE_DB_PATH)
        self.notifier = notifier or build_notifier()
        self.clock = clock or RealClock()
        self.feed = feed
        self.exchange = exchange
        self.engine = None
        self._last_publish = 0.0
        self._stale_alerted = False
        self._accounts = {}
        self._accounts_at = 0.0

    # ---- capital: one pool per book, re-pinned explicitly each trading day ----
    def _balance_fn(self, mode, client):
        override = self.cfg.get("sizing_capital_override")
        if override:
            return lambda: float(override)
        if mode == "signal" or client is None:
            bal = get_account_balance("master", path=MASTER_RISK_CONFIG_PATH)
            return lambda: bal
        return client.get_cash_balance

    def _pin_day_capital(self):
        cam = CapitalAllocationManager(LIVE_CAPITAL_STATE_PATH)
        from client_manager.loaders.account_risk_loader import get_allocation_mode
        _, pct = get_allocation_mode("master", path=MASTER_RISK_CONFIG_PATH)
        for mode, fn in self.balance_fns.items():
            try:
                bal = float(fn())
                val = cam.reset(CapitalAllocationManager.shared_pool_key(BOOK_ACCOUNTS[mode]), bal, pct)
                self.engine.event("info", "capital", f"{mode}: pinned pool {val:.2f} ({pct:.0%} of {bal:.2f})")
            except Exception as e:
                self.engine.event("error", "capital", f"{mode}: could not read balance: {e}")

    def build(self):
        cfg = self.cfg
        symbols = cfg.get("symbols", ["BTCUSD"])
        self.feed = self.feed or DeltaCandleFeed(symbols, cfg.get("history_days", 60), cfg.get("api_lag_seconds", 2))
        if self.exchange is None:
            self.exchange = build_exchange_clients(cfg)
        contexts = {s: SymbolContextManager(s) for s in symbols}
        for s in symbols:
            hist = self.feed.fetch_history(s)
            contexts[s].set_history(hist)
            log.info("%s history: %s bars, %s -> %s", s, len(hist), hist.index.min(), hist.index.max())

        self.engine = LiveEngine(cfg, self.store, self.notifier, contexts, clock=self.clock, ltp_fn=self.feed.ltp,
                                 exchange_clients={m: c for m, (c, _) in self.exchange.items()})

        # one guard (ledger) + one balance per book, shared by all strategies of that book
        execs = {"signal": SignalExecution(self.feed.ltp)}
        clients = {"signal": None}
        for mode, (client, orders) in self.exchange.items():
            execs[mode] = ExchangeExecution(orders)
            clients[mode] = client
        guards = {m: build_limit_guard("master", MASTER_RISK_CONFIG_PATH, day_fn=cfg.day_of) for m in execs}
        self.balance_fns = {m: self._balance_fn(m, clients[m]) for m in execs}

        for sid in cfg.enabled_strategies():
            books = {m: build_order_manager_for(BOOK_ACCOUNTS[m], sid, execs[m], MASTER_RISK_CONFIG_PATH,
                                                get_balance_fn=self.balance_fns[m],
                                                capital_allocation_state_path=LIVE_CAPITAL_STATE_PATH,
                                                limit_guard=guards[m], risk_account_id="master")
                     for m in execs}
            gw = StrategyGateway(self.engine, sid, books)
            self.engine.add_strategy(build_strategy(sid, gw, contexts), gw)

        self._pin_day_capital()
        self.engine.on_new_day = self._pin_day_capital
        for s in symbols:
            self.engine.catch_up(s)
        self.engine.restore_positions()
        envs = [f"{m}: {c.env_label} {c.base_url}" for m, (c, _) in self.exchange.items()] or ["signal mode only (no Delta keys)"]
        modes = [f"{sid}: {cfg.execution(sid)}" for sid in self.engine.strategies]
        self.engine.event("info", "start", "engine started | " + " | ".join(envs + modes))
        if cfg.get("telegram_alerts"):
            self.notifier.send(messages.started(envs + modes), "alerts")
        return self.engine

    # ---- loop ----
    def account_balances(self, max_age=30):
        """Per book: what sizing sees (available balance) + Delta's wallet rows.
        Delta is asked at most every `max_age` seconds; errors are reported, never raised."""
        if time.time() - self._accounts_at < max_age and self._accounts:
            return self._accounts
        out = {}
        for mode, fn in getattr(self, "balance_fns", {}).items():
            row = {"account": BOOK_ACCOUNTS[mode], "mode": mode, "currency": "USD",
                   "source": "risk config" if mode == "signal" else "Delta"}
            if self.cfg.get("sizing_capital_override"):
                row["source"] = "sizing_capital_override"
            try:
                row["sizing_balance"] = float(fn())
            except Exception as e:
                row["error"] = str(e)
            client = self.exchange.get(mode, (None, None))[0]
            if client is not None:
                row["environment"] = client.env_label
                try:
                    row["wallets"] = [{k: w.get(k) for k in WALLET_KEYS if k in w}
                                      for w in client.get_wallets() or []
                                      if float(w.get("balance") or 0) or float(w.get("available_balance") or 0)]
                except Exception as e:
                    row["error"] = str(e)
            out[mode] = row
        self._accounts, self._accounts_at = out, time.time()
        return out

    def publish(self, force=False):
        if force or time.time() - self._last_publish >= 5:
            extra = {"feed_age_sec": self.feed.seconds_since_update(),
                     "environments": {m: c.env_label for m, (c, _) in self.exchange.items()},
                     "ltp": {s: self.feed.ltp(s) for s in self.cfg.get("symbols", ["BTCUSD"])},
                     "accounts": self.account_balances()}
            try:
                extra["manual_positions"] = manual = self.engine.reconcile_exchange()
                for rows in manual.values():          # prices for uPnL of hand-opened positions
                    for pos in rows:
                        sym = pos.get("product_symbol") or (pos.get("product") or {}).get("symbol")
                        if sym and sym not in extra["ltp"]:
                            extra["ltp"][sym] = self.feed.ltp(sym)
            except Exception as e:
                log.debug("manual positions: %s", e)
            self.engine.snapshot(extra)
            self._last_publish = time.time()

    def _poll_bars(self):
        new = self.feed.finalize_upto()
        for symbol, df in new.items():
            for ts, row in df.iterrows():
                self.engine.on_closed_bar(symbol, ts, row.to_dict(), live=True)
                if pd.Timestamp(ts) + pd.Timedelta(minutes=1) > pd.Timestamp(self.clock.now()) - pd.Timedelta(minutes=2):
                    self._stale_alerted = False
        return new

    def _watchdog(self):
        stale = self.cfg.get("feed_stale_alert_sec", 150)
        for s, last in self.engine.last_bar.items():
            age = (pd.Timestamp(self.clock.now()) - (last + pd.Timedelta(minutes=1))).total_seconds()
            if age > stale and not self._stale_alerted:
                self._stale_alerted = True
                self.engine.event("warning", "feed", f"{s}: no new closed bar for {age:.0f}s")
                if self.cfg.get("telegram_alerts"):
                    self.notifier.send(messages.alert(f"{s} feed stale: no new bar for {age:.0f}s"), "alerts")

    def run(self):
        self.build()
        delay = self.cfg.get("candle_close_delay_seconds", 3)
        next_poll = 0.0
        try:
            while True:
                now = self.clock.now()
                if time.time() >= next_poll:
                    try:
                        self._poll_bars()
                    except Exception as e:
                        self.engine.error("poll", e)
                    self._watchdog()
                    nxt = (now.replace(second=0, microsecond=0) + dt.timedelta(minutes=1, seconds=delay))
                    next_poll = time.time() + max(1.0, (nxt - self.clock.now()).total_seconds())
                try:
                    self.engine.process_commands()
                except Exception as e:
                    self.engine.error("commands", e)
                self.publish()
                self.clock.sleep(1.0)
        except KeyboardInterrupt:
            log.info("stopped by user")
        finally:
            try:
                self.store.put("status", dict(self.store.get("status", {}) or {}, running=False))
                self.engine.event("info", "stop", "engine stopped")
            except Exception:
                pass
            self.notifier.flush()


def run_live():
    setup_logging()
    LiveSession().run()
