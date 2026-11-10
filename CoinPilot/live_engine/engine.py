"""LiveEngine: the per-minute loop around the SAME StrategyRunner the backtest uses.

After 1-minute bar M is closed:
  1. the bar is appended to the symbol's context (5m/15m rebuilt on close)
  2. StrategyRunner.step(symbol, M): exits + armed entries on M, then on_bar
     on a 15m close -- identical calls to the backtest
Between bars: dashboard commands, exchange reconcile, status snapshot.
"""

import datetime as dt
import logging
from dataclasses import asdict

import pandas as pd

from config_files.instrument_config import get_contract_value
from live_engine import messages
from live_engine.broker_router import BOOK_ACCOUNTS
from shared.indicators.levels import add_daily_levels, latest_daily_level_snapshot
from shared.order_core.trade_record import TradeRecord
from shared.risk_core.risk_manager import estimate_liquidation_price
from shared.runner.strategy_runner import StrategyRunner

log = logging.getLogger("live.engine")


class LiveEngine:
    def __init__(self, cfg, store, notifier, contexts, clock=None, ltp_fn=None, exchange_clients=None):
        self.cfg = cfg
        self.store = store
        self.notifier = notifier
        self.contexts = contexts                  # symbol -> SymbolContextManager
        self.clock = clock
        self.ltp_fn = ltp_fn or (lambda s: None)
        self.exchange_clients = exchange_clients or {}   # mode -> DeltaClient (paper/live)
        self.strategies = {}                      # sid -> strategy
        self.gateways = {}                        # sid -> StrategyGateway
        self.runner = None
        self.catchup = False
        self.paused_all = False
        self.current_day = None
        self.last_bar = {}
        self.on_new_day = None                    # callback: re-pin the day's capital

    # ---------------------------------------------------------------- setup
    def add_strategy(self, strategy, gateway):
        self.strategies[strategy.strategy_id] = strategy
        self.gateways[strategy.strategy_id] = gateway
        self.runner = StrategyRunner(list(self.strategies.values()), self.contexts)

    def now(self):
        return self.clock.now() if self.clock else dt.datetime.now(dt.timezone.utc)

    # ---------------------------------------------------------------- per bar
    def on_closed_bar(self, symbol, ts, row, live=True):
        ctx = self.contexts[symbol]
        ctx.append_minute(ts, row)
        self.last_bar[symbol] = ts
        too_old = (pd.Timestamp(self.now()) - (ts + pd.Timedelta(minutes=1))) > pd.Timedelta(
            minutes=self.cfg.get("max_signal_age_minutes", 2))
        suppress = (not live) or too_old
        for s in self.strategies.values():
            s.suppress_orders = suppress
        try:
            self.runner.step(symbol, ts)
        except Exception as e:
            self.error("step", e, ts)
        finally:
            for s in self.strategies.values():
                s.suppress_orders = False
        if too_old and live:
            log.warning("bar %s %s is %s old -- processed with orders suppressed", symbol, ts, pd.Timestamp(self.now()) - ts)
        self._publish_strategy_events()
        self._day_rollover(ts)
        self._flatten_check(ts)

    def catch_up(self, symbol):
        """Replay all stored history with orders suppressed so every strategy's
        internal state is exactly what the backtest would have at this point."""
        ctx = self.contexts[symbol]
        one = ctx.one_minute
        ctx.precompute(one)
        self.catchup = True
        for s in self.strategies.values():
            s.suppress_orders = True
        try:
            for ts in one.index:
                self.runner.step(symbol, ts)
        finally:
            for s in self.strategies.values():
                s.suppress_orders = False
                s.drain_events()
            self.catchup = False
        ctx.set_history(one)
        if not one.empty:
            self.last_bar[symbol] = one.index.max()
            self.current_day = self.cfg.day_of(one.index.max())

    # ---------------------------------------------------------------- recording
    def record_fill(self, sid, mode, order, res, om):
        rec = res["record"]
        symbol = order["symbol"]
        signal = (order.get("analysis") or {}).get("signal") or {}
        row = asdict(rec)
        row.pop("time")
        analysis = row.pop("analysis", {})
        ex = getattr(om.broker_order, "get_result", lambda _o: {})(res["order_id"]) or {}
        self.store.add_trade(dict(
            row, ts=pd.Timestamp(rec.time).isoformat(), trade_date=str(self.cfg.day_of(rec.time)),
            account=BOOK_ACCOUNTS[mode], mode=mode, contract_value=get_contract_value(symbol),
            intended_price=order.get("price"), broker_status=ex.get("broker_status"),
            order_ids=ex.get("order_ids"), analysis=analysis,
        ))
        strat = self.strategies.get(sid)
        if rec.intent == "open":
            self.event("info", "entry", f"{mode.upper()} {sid} {rec.side} {rec.size:g} {symbol} @ {rec.price:.2f}", sid,
                       {"sl": rec.sl, "tp": rec.tp, "sizing": analysis.get("sizing")})
            if self.cfg.get("telegram_signals") and signal:
                self.notifier.send(messages.entry(mode, symbol, signal, rec.price, rec.sl, rec.tp), "signals")
        else:
            pos = (strat.positions.get(symbol) if strat else None) or {}
            entry_px = pos.get("entry_price") or rec.price
            side = pos.get("side") or ("Long" if rec.side == "SELL" else "Short")
            self.event("info", "exit", f"{mode.upper()} {sid} {rec.side} {rec.size:g} {symbol} @ {rec.price:.2f} ({rec.reason})", sid)
            if self.cfg.get("telegram_signals"):
                self.notifier.send(messages.exit_(mode, symbol, side, entry_px, rec.price, rec.reason or "exit"), "signals")

    def record_reject(self, sid, mode, order, res):
        reason = res.get("reason", res.get("status"))
        self.event("warning", "rejected", f"{mode.upper()} {sid} {order['symbol']} {order.get('intent')}: {reason}", sid,
                   {"order": {k: v for k, v in order.items() if k != "analysis"}, "sizing": res.get("sizing")})
        if self.cfg.get("telegram_alerts"):
            self.notifier.send(messages.rejection(mode, sid, order["symbol"], reason), "alerts")

    def event(self, level, kind, message, sid=None, data=None):
        getattr(log, "warning" if level in ("warning", "error") else "info")("[%s] %s", kind, message)
        self.store.add_event(level, kind, message, sid, data)

    def error(self, where, exc, ts=None):
        log.exception("error in %s at %s", where, ts)
        self.event("error", "error", f"{where}: {exc}", data={"bar": str(ts)})
        if self.cfg.get("telegram_alerts"):
            self.notifier.send(messages.alert(f"{where}: {exc}"), "alerts")

    def _publish_strategy_events(self):
        for sid, s in self.strategies.items():
            for when, kind, msg, data in s.drain_events():
                if kind in ("signal",):
                    continue        # the entry fill / rejection is the record
                self.event("info" if kind != "order_rejected" else "warning", kind, msg, sid,
                           {k: v for k, v in data.items() if k != "order"})

    # ---------------------------------------------------------------- daily
    def _day_rollover(self, ts):
        day = self.cfg.day_of(ts + pd.Timedelta(minutes=1))
        if self.current_day is None:
            self.current_day = day
            return
        if day == self.current_day:
            return
        self.current_day = day
        self.event("info", "day_rollover", f"new trading day {day}")
        if self.on_new_day is not None and not self.catchup:
            try:
                self.on_new_day()
            except Exception as e:
                log.warning("day capital re-pin failed: %s", e)
        for symbol, ctx in self.contexts.items():
            try:
                f15 = ctx.frame("15m")
                levels = latest_daily_level_snapshot(add_daily_levels(f15, lookback=60, min_history=10))
                if self.cfg.get("telegram_signals"):
                    self.notifier.send(messages.daily_levels(symbol, levels), "signals")
            except Exception as e:
                log.warning("daily levels failed: %s", e)

    def _flatten_check(self, ts):
        t = self.cfg.get("flatten_time_utc")
        if not t:
            return
        hh, mm = map(int, t.split(":"))
        end = ts + pd.Timedelta(minutes=1)
        if end.hour == hh and end.minute == mm:
            self.close_all("flatten_time_utc", block=False)

    # ---------------------------------------------------------------- commands
    def process_commands(self):
        for c in self.store.pending_commands():
            import json
            p = json.loads(c["payload"] or "{}")
            try:
                ok, msg = self._run_command(c["type"], p)
            except Exception as e:
                ok, msg = False, str(e)
            self.store.finish_command(c["id"], ok, msg)
            self.event("info" if ok else "warning", "command", f"{c['type']}: {msg}", p.get("strategy"))
            if self.cfg.get("telegram_alerts"):
                self.notifier.send(messages.alert(f"Dashboard: {c['type']} -> {msg}"), "alerts")

    def _run_command(self, ctype, p):
        sid = p.get("strategy")
        if ctype == "close_position":
            return self.close_position(sid, p["symbol"], "manual_close", block=True)
        if ctype == "close_strategy":
            return self.close_strategy(sid, "manual_close", block=True)
        if ctype == "close_all":
            return self.close_all("manual_close_all", block=True)
        if ctype == "pause_strategy":
            self.strategies[sid].blocked_reason = "paused from dashboard"
            return True, f"{sid} paused"
        if ctype == "resume_strategy":
            self.strategies[sid].blocked_reason = None
            return True, f"{sid} resumed"
        if ctype == "pause_all":
            for s in self.strategies.values():
                s.blocked_reason = "all paused from dashboard"
            return True, "all paused"
        if ctype == "resume_all":
            for s in self.strategies.values():
                s.blocked_reason = None
            return True, "all resumed"
        return False, f"unknown command {ctype}"

    def close_position(self, sid, symbol, reason, block=False):
        s = self.strategies[sid]
        if symbol not in s.positions:
            return False, f"{sid} has no open {symbol} position"
        pos = s.positions[symbol]
        price = self.ltp_fn(symbol) or float(self.contexts[symbol].minute_bar(self.last_bar[symbol])["close"])
        res = s.send_order({"symbol": symbol, "side": "SELL" if pos["side"] == "Long" else "BUY", "intent": "close",
                            "price": price, "bar_time": pd.Timestamp(self.now()), "reason": reason})
        if block:
            s.blocked_reason = "blocked after manual close (Resume to re-enable)"
        return res.get("status") == "filled", res.get("status")

    def close_strategy(self, sid, reason, block=False):
        out = [self.close_position(sid, sym, reason, block) for sym in list(self.strategies[sid].positions)]
        return all(o[0] for o in out) if out else True, f"{len(out)} position(s) closed"

    def close_all(self, reason, block=False):
        res = [self.close_strategy(sid, reason, block) for sid in self.strategies]
        return all(r[0] for r in res), "all strategies flattened"

    # ---------------------------------------------------------------- restart
    def restore_positions(self):
        """Rebuild open positions from the store after a restart, then compare
        with what Delta actually holds (paper/live). Mismatch -> alert, never auto-fix."""
        restored = []
        for p in self.store.open_positions():
            sid, mode, symbol = p["strategy"], p["mode"], p["symbol"]
            gw = self.gateways.get(sid)
            if gw is None or mode not in gw.books:
                self.event("warning", "reconcile", f"open {mode} {sid} {symbol} position in store but strategy/book not running", sid, p)
                continue
            om = gw.books[mode]
            side = "BUY" if p["size"] > 0 else "SELL"
            om.trade_log.append(TradeRecord(strategy_id=sid, symbol=symbol, time=pd.Timestamp(p["opened_at"]), side=side,
                                            price=p["avg_price"], size=abs(p["size"]), status="filled",
                                            contract=p["contract"], sl=p["sl"], tp=p["tp"], intent="open",
                                            leverage=p["leverage"] or 1, reason="restored"))
            opened = pd.Timestamp(p["opened_at"]).floor("min")
            self.strategies[sid].positions[symbol] = {
                "side": "Long" if p["size"] > 0 else "Short", "entry_price": p["avg_price"], "entry_time": opened,
                "entry_time_bar": opened, "size": abs(p["size"]), "sl": p["sl"], "tp": p["tp"]}
            restored.append(p)
            self.event("info", "reconcile", f"restored {mode} {sid} {symbol} {p['size']:+g} @ {p['avg_price']:.2f}", sid)
        self.reconcile_exchange(alert=True)
        return restored

    def reconcile_exchange(self, alert=False):
        """paper/live: bot-owned positions vs Delta's. Returns manual (non-bot) positions."""
        manual = {}
        for mode, client in self.exchange_clients.items():
            try:
                ex = {}
                for pos in client.get_positions():
                    size = int(pos.get("size") or 0)
                    if size:
                        sym = pos.get("product_symbol") or (pos.get("product") or {}).get("symbol")
                        ex[sym] = pos
            except Exception as e:
                log.warning("reconcile %s failed: %s", mode, e)
                continue
            bot = {}
            for sid, gw in self.gateways.items():
                om = gw.books.get(mode)
                if om is None:
                    continue
                for c, size in om.open_positions().items():
                    bot[c] = bot.get(c, 0) + size
            for sym, pos in ex.items():
                b = bot.get(sym, 0)
                if b == 0:
                    manual.setdefault(mode, []).append(pos)
                elif int(pos["size"]) != int(b) and alert:
                    self.event("warning", "reconcile", f"{mode}: Delta holds {pos['size']} {sym}, bot expects {b:+g}")
            for sym, b in bot.items():
                if sym not in ex and alert:
                    self.event("warning", "reconcile", f"{mode}: bot expects {b:+g} {sym} but Delta is flat "
                                                       "(stop/target probably filled while the engine was off)")
        return manual

    # ---------------------------------------------------------------- status
    def snapshot(self, extra=None):
        positions = []
        for sid, gw in self.gateways.items():
            s = self.strategies[sid]
            for (mode, contract), size in gw.open_positions().items():
                p = s.positions.get(contract, {})
                last = self.ltp_fn(contract)
                if not last and contract in self.last_bar:
                    last = float(self.contexts[contract].minute_bar(self.last_bar[contract])["close"])
                cv = get_contract_value(contract)
                avg = p.get("entry_price")
                lev = float(gw.books[mode].risk_profile.max_leverage or 1)
                upnl = (last - avg) * size * cv if (last and avg) else None
                notional = abs(size) * (avg or 0) * cv
                positions.append({
                    "strategy": sid, "mode": mode, "account": BOOK_ACCOUNTS[mode], "symbol": contract, "size": size,
                    "side": p.get("side"), "entry_price": avg, "last_price": last, "sl": p.get("sl"), "tp": p.get("tp"),
                    "unrealised_pnl": upnl, "notional": notional, "margin_used": notional / lev if lev else None,
                    "liquidation_est": estimate_liquidation_price("BUY" if size > 0 else "SELL", avg, lev) if avg else None,
                    "opened_at": str(p.get("entry_time")),
                })
        snap = {
            "heartbeat": dt.datetime.now(dt.timezone.utc).isoformat(),
            "running": True,
            "strategies": {sid: {"enabled": True, "execution": self.cfg.execution(sid),
                                 "blocked": s.blocked_reason, "books": list(self.gateways[sid].books),
                                 "open": len(s.positions),
                                 # armed = a confirmed signal waiting for its 1m breakout
                                 "armed": sum(1 for st in (getattr(s, "state", None) or {}).values()
                                              if getattr(st, "waiting", None))}
                           for sid, s in self.strategies.items()},
            "positions": positions,
            "last_bar": {k: str(v) for k, v in self.last_bar.items()},
            "trading_day": str(self.current_day),
        }
        snap.update(extra or {})
        self.store.put("status", snap)
        return snap
