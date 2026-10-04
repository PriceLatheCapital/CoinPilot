"""The real LiveSession wiring (books, gateway, store, commands, snapshot)
driven by a fake feed + clock: no network, no Delta keys (signal mode)."""

import datetime as dt
import tempfile
from pathlib import Path

import pandas as pd

import client_manager.loaders.account_risk_loader as arl
import live_engine.live_session as ls
from config_files.project_config import ACCOUNTS_DIR
from live_engine.notifier import NullNotifier
from live_engine.settings import LiveConfig
from live_engine.store import LiveStore
from live_engine.tests.synthetic import synthetic_minutes


class FakeFeed:
    def __init__(self, one, start):
        self.one, self.start = one, pd.Timestamp(start, tz="UTC")
        self.pending = list(one.loc[self.start:].iterrows())

    def fetch_history(self, s):
        return self.one.loc[: self.start - pd.Timedelta(minutes=1)]

    def finalize_upto(self, minute=None):
        if not self.pending:
            return {"BTCUSD": self.one.iloc[0:0]}
        ts, row = self.pending.pop(0)
        return {"BTCUSD": pd.DataFrame([row], index=pd.DatetimeIndex([ts]))}

    def ltp(self, s):
        return None

    def seconds_since_update(self):
        return 1.0


class Clock:
    t = None

    def now(self):
        return self.t

    def sleep(self, s):
        pass


def test_session_signal_mode():
    one = synthetic_minutes(days=20, gaps=40)
    tmp = Path(tempfile.mkdtemp())
    risk = ACCOUNTS_DIR / "master_risk_config.example.json"
    ls.MASTER_RISK_CONFIG_PATH = risk
    ls.LIVE_CAPITAL_STATE_PATH = tmp / "cap.json"
    store = LiveStore(tmp / "live.db")
    clock = Clock()
    feed = FakeFeed(one, "2026-08-16")
    clock.t = dt.datetime(2026, 8, 16, 0, 0, 3, tzinfo=dt.timezone.utc)
    sess = ls.LiveSession(cfg=LiveConfig(static={}), store=store, notifier=NullNotifier(), clock=clock,
                          feed=feed, exchange={})
    eng = sess.build()
    n = 0
    while feed.pending:
        ts = feed.pending[0][0]
        clock.t = (ts + pd.Timedelta(minutes=1, seconds=3)).to_pydatetime()
        sess._poll_bars()
        n += 1
        if n == 300:
            store.add_command("pause_strategy", {"strategy": "ema_segment"})
            eng.process_commands()
            assert eng.strategies["ema_segment"].blocked_reason
            store.add_command("resume_strategy", {"strategy": "ema_segment"})
            eng.process_commands()
        if eng.strategies["ema_segment"].positions and n % 50 == 0:
            snap = eng.snapshot()
            assert snap["positions"] and snap["positions"][0]["mode"] == "signal"
    t = store.trades_df()
    assert not t.empty and set(t["mode"]) == {"signal"} and set(t["account"]) == {"signals"}
    print(t[["ts", "side", "intent", "price", "size", "reason"]].to_string())
    # restart: a fresh engine on the same store restores any open position
    open_now = store.open_positions()
    sess2 = ls.LiveSession(cfg=LiveConfig(static={}), store=store, notifier=NullNotifier(), clock=clock,
                           feed=FakeFeed(one, "2026-08-21"), exchange={})
    eng2 = sess2.build()
    assert len(eng2.strategies["ema_segment"].positions) == len(open_now)
    print("events:", [e["kind"] for e in store.events(20)])


if __name__ == "__main__":
    test_session_signal_mode()
    print("PASS")
