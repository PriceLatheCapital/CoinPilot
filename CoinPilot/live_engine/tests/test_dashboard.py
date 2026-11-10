"""Dashboard API + analytics + backtest run store on temp stores / temp configs
(no engine, no Delta, no secrets)."""

import datetime as dt
import json
import shutil

import pandas as pd
import pytest
from fastapi.testclient import TestClient

import dashboard.app.main as main
from config_files.project_config import ACCOUNTS_DIR
from dashboard.analytics import metrics
from dashboard.app.serialize import clean
from live_engine.store import LiveStore
from shared.trade_manager.backtest_store import BacktestRunStore


def _fill(store, ts, side, intent, size, price, mode="signal", sid="ema_segment", fees=0.0, reason=None):
    acc = {"signal": "signals", "paper": "master_paper", "live": "master"}[mode]
    store.add_trade(dict(ts=ts, trade_date=ts[:10], account=acc, mode=mode, strategy_id=sid, symbol="BTCUSD",
                         contract="BTCUSD", side=side, intent=intent, size=size, contract_value=0.001, price=price,
                         intended_price=price, leverage=10, fees=fees, funding=0.0, sl=None, tp=None, reason=reason,
                         entry_number=1, status="filled", broker_status="simulated", order_ids=[], analysis={}))


@pytest.fixture
def env(tmp_path, monkeypatch):
    sandbox = tmp_path / "risk"
    sandbox.mkdir()
    shutil.copy(ACCOUNTS_DIR / "master_risk_config.example.json", sandbox / "master_risk_config.json")
    shutil.copy(ACCOUNTS_DIR / "client_risk_config.example.json", sandbox / "client_risk_config.json")
    live_cfg = tmp_path / "live_config.json"
    live_cfg.write_text(json.dumps({"strategies": {"ema_segment": {"enabled": True, "execution": "signal"}}}))
    monkeypatch.setenv("COINPILOT_RISK_SANDBOX", str(sandbox))
    monkeypatch.setenv("COINPILOT_LIVE_CONFIG", str(live_cfg))
    monkeypatch.setenv("COINPILOT_LIVE_DB", str(tmp_path / "live.db"))
    monkeypatch.setenv("COINPILOT_LIVE_CAPITAL_STATE", str(tmp_path / "live_capital_state.json"))
    monkeypatch.setenv("COINPILOT_BACKTESTS_DIR", str(tmp_path / "backtests"))
    monkeypatch.setattr(main, "MASTER_CREDENTIALS_PATH", tmp_path / "none.json")
    monkeypatch.setattr(main, "CLIENT_CREDENTIALS_PATH", tmp_path / "none2.json")
    store = LiveStore(tmp_path / "live.db")
    return {"client": TestClient(main.app), "store": store, "sandbox": sandbox, "live_cfg": live_cfg, "tmp": tmp_path}


def _heartbeat(store, age_sec=0, **extra):
    hb = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=age_sec)).isoformat()
    store.put("status", dict({"heartbeat": hb, "running": True, "positions": [],
                              "strategies": {"ema_segment": {"enabled": True, "execution": "signal",
                                                             "blocked": None, "books": ["signal"], "open": 0, "armed": 1}}},
                             **extra))


# ------------------------------------------------------------------ analytics
def test_round_trips_long_short_partial_and_fees(env):
    s = env["store"]
    _fill(s, "2026-09-01T01:00:00+00:00", "BUY", "open", 100, 60000, fees=1.0)
    _fill(s, "2026-09-01T02:00:00+00:00", "SELL", "close", 100, 61000, fees=1.0, reason="target")    # +100 gross
    _fill(s, "2026-09-02T01:00:00+00:00", "SELL", "open", 200, 60000, fees=2.0)
    _fill(s, "2026-09-02T02:00:00+00:00", "BUY", "close", 100, 60500, fees=1.0)                       # -50
    _fill(s, "2026-09-02T03:00:00+00:00", "BUY", "close", 100, 61000, fees=1.0, reason="stop")      # -100
    _fill(s, "2026-09-03T01:00:00+00:00", "BUY", "open", 10, 62000, mode="paper")                    # still open
    closed, still_open = metrics.closed_trades(s.trades_df())
    assert len(closed) == 2 and len(still_open) == 1 and still_open[0]["mode"] == "paper"
    long_, short = closed.iloc[0], closed.iloc[1]
    assert long_["side"] == "Long" and long_["gross_pnl"] == pytest.approx(100) and long_["net_pnl"] == pytest.approx(98)
    assert long_["points"] == pytest.approx(1000)
    assert short["side"] == "Short" and short["size"] == 200 and short["gross_pnl"] == pytest.approx(-150)
    assert short["net_pnl"] == pytest.approx(-154) and short["exit_price"] == pytest.approx(60750)
    assert short["points"] == pytest.approx(-750)
    cap = {"total": 1000.0, "allocated": {"ema_segment": 500.0}}
    st = metrics.stats(closed, cap)
    assert st["trade_count"] == 2 and st["win_rate"] == 0.5 and st["net_profit"] == pytest.approx(-56)
    assert st["return_on_capital"] == pytest.approx(-0.056) and st["return_on_allocated_capital"] == pytest.approx(-0.112)
    eq = metrics.equity_curve(closed, cap)
    assert eq["max_drawdown"] == pytest.approx(-154) and eq["final_growth_pct"] == pytest.approx(-0.056)
    assert metrics.equity_curve(closed, cap, "allocated")["base"] == 500
    assert [d["date"] for d in metrics.daily_pnl(closed)] == ["2026-09-01", "2026-09-02"]
    wd = {w["label"]: w["trades"] for w in metrics.weekday_pnl(closed)}
    assert len(wd) == 7 and wd["Tue"] == 1 and wd["Wed"] == 1      # 2026-09-01 is a Tuesday


def test_flip_in_one_fill_splits_into_two_trades():
    rows = [dict(id=i, ts=f"2026-09-01T0{i}:00:00+00:00", trade_date="2026-09-01", account="signals", mode="signal",
                 strategy_id="x", symbol="BTCUSD", contract="BTCUSD", side=side, size=size, price=px, contract_value=1,
                 leverage=1, fees=0, funding=0, reason=None, status="filled")
            for i, (side, size, px) in enumerate([("BUY", 1, 100), ("SELL", 3, 110), ("BUY", 2, 100)], start=1)]
    closed, still_open = metrics.closed_trades(pd.DataFrame(rows))
    assert list(closed["side"]) == ["Long", "Short"] and list(closed["gross_pnl"]) == [10, 20] and not still_open


def test_resolve_range_backtest_anchors_on_last_day():
    t = pd.DataFrame({"trade_date": ["2025-01-05", "2025-03-01"]})
    s, e = metrics.resolve_range(t, "1m")
    assert e == pd.Timestamp("2025-03-01") and s == pd.Timestamp("2025-01-30")
    assert metrics.resolve_range(t, "ytd")[0] == pd.Timestamp("2025-01-01")
    assert metrics.resolve_range(t, "all") == (None, None)


def test_serialize_clean():
    import numpy as np
    out = clean({"a": float("nan"), "b": np.int64(3), "c": [np.float64(1.5), float("inf")], "d": dt.date(2026, 1, 2)})
    assert out == {"a": None, "b": 3, "c": [1.5, None], "d": "2026-01-02"}


# ------------------------------------------------------------------ backtest store
def test_backtest_store_save_and_read(env):
    from config_files.instrument_config import get_contract_value
    from shared.trade_manager.backtest_store import to_fills
    t = pd.DataFrame([
        dict(strategy_id="ema_segment", symbol="BTCUSD", time=pd.Timestamp("2026-08-03 10:00", tz="UTC"), side="BUY",
             price=60000.0, size=50, status="filled", contract="BTCUSD", intent="open", leverage=10, fees=0.5, funding=0.0),
        dict(strategy_id="ema_segment", symbol="BTCUSD", time=pd.Timestamp("2026-08-04 01:00", tz="UTC"), side="SELL",
             price=61500.0, size=50, status="filled", contract="BTCUSD", intent="close", leverage=10, fees=0.5, funding=0.0,
             reason="target"),
        dict(strategy_id="ema_segment", symbol="BTCUSD", time=pd.Timestamp("2026-08-05 01:00", tz="UTC"), side="BUY",
             price=1.0, size=1, status="rejected", contract="BTCUSD", intent="open", leverage=10, fees=0.0, funding=0.0),
    ])
    store = BacktestRunStore()
    metas = store.save("master", to_fills(t, "master", get_contract_value), 1000.0, {"ema_segment": 900.0}, label="smoke")
    assert metas[0]["run_period"] == "20260803_20260804" and metas[0]["trades"] == 1 and metas[0]["fills"] == 2
    assert (env["tmp"] / "backtests" / "master" / "ema_segment" / "20260803_20260804.parquet").exists()
    f = store.fills("master")
    assert list(f["intent"]) == ["open", "close"] and set(f["mode"]) == {"backtest"}
    closed, _ = metrics.closed_trades(f)
    assert closed.iloc[0]["points"] == pytest.approx(1500)
    # saving again replaces that run rather than adding a duplicate
    store.save("master", to_fills(t, "master", get_contract_value), 1000.0, {"ema_segment": 900.0})
    assert len(store.runs()) == 1 and len(store.fills("master")) == 2


def test_run_backtest_save(env):
    from live_engine.tests.synthetic import synthetic_minutes
    from shared.runner.backtest import run_backtest
    res = run_backtest(["ema_segment"], {"BTCUSD": synthetic_minutes(days=20, gaps=40)},
                       risk_config_path=env["sandbox"] / "master_risk_config.json", save=True, label="synthetic")
    assert res["saved"] and res["saved"][0]["strategy"] == "ema_segment"
    m = res["saved"][0]
    assert m["total_capital"] == 1000 and m["allocated_capital"] == pytest.approx(900)      # shared 90% x 100%
    assert m["settings"]["risk"]["max_leverage"] == 10
    r = env["client"].get("/api/results", params={"mode": "backtest", "account": "master"}).json()
    assert r["available"] and not r["empty"] and r["stats"]["total_capital"] == 1000
    assert r["stats"]["trade_count"] == len(r["trades"]) == m["trades"]


# ------------------------------------------------------------------ API
def test_meta_results_accounts_and_static(env):
    c, s = env["client"], env["store"]
    _fill(s, "2026-09-01T01:00:00+00:00", "BUY", "open", 100, 60000)
    _fill(s, "2026-09-01T02:00:00+00:00", "SELL", "close", 100, 61000)
    m = c.get("/api/meta").json()
    assert m["live"]["available"] and m["live"]["accounts"] == ["signals"]
    assert m["live"]["strategies"] == {"signals": ["ema_segment"]}
    assert not m["backtest"]["available"] and m["backtest"]["accounts"] == []
    assert m["app"]["credentials"]["master_environments"] == []
    r = c.get("/api/results", params={"mode": "live", "account": "signals", "preset": "all"}).json()
    assert r["stats"]["trade_count"] == 1 and r["stats"]["net_profit"] == pytest.approx(100)
    assert r["stats"]["total_capital"] == 1000            # master account_balance (signals book sizes like master)
    assert r["equity"]["final_growth_pct"] == pytest.approx(0.1) and len(r["weekday"]) == 7
    alloc = c.get("/api/results", params={"mode": "live", "account": "signals", "basis": "allocated"}).json()
    assert alloc["equity"]["base"] == pytest.approx(900)
    assert c.get("/api/results", params={"mode": "bogus"}).status_code == 404
    assert c.get("/api/results", params={"mode": "backtest"}).json()["available"] is False
    a = c.get("/api/accounts", params={"mode": "live"}).json()
    assert a["accounts"][0]["account"] == "signals" and a["accounts"][0]["trades"] == 1
    assert a["accounts"][0]["strategies"][0]["strategy"] == "ema_segment"
    idx = c.get("/")
    assert idx.status_code == 200 and "CoinPilot" in idx.text and idx.headers["cache-control"] == "no-store"
    js = c.get("/static/js/app.js")
    assert js.status_code == 200 and js.headers["cache-control"] == "no-cache"


def test_status_accounts_positions_manual(env):
    c, s = env["client"], env["store"]
    pos = {"strategy": "ema_segment", "mode": "signal", "account": "signals", "symbol": "BTCUSD", "size": 50,
           "side": "Long", "entry_price": 60000, "last_price": 60500, "unrealised_pnl": 25.0, "notional": 3000,
           "margin_used": 300, "liquidation_est": 54300}
    manual = {"paper": [{"product_symbol": "BTCUSD", "size": -20, "entry_price": "61000", "margin": "12.5",
                         "liquidation_price": "70000", "realized_pnl": "0", "user_id": 999}]}
    _heartbeat(s, positions=[pos], manual_positions=manual, ltp={"BTCUSD": 60500.0},
               environments={"paper": "TESTNET"},
               accounts={"signal": {"account": "signals", "mode": "signal", "sizing_balance": 1000.0}})
    today = str(main.source().anchor_today)
    _fill(s, f"{today}T00:30:00+00:00", "BUY", "open", 10, 60000)
    s.add_event("error", "error", "boom")
    st = c.get("/api/live/status").json()
    assert st["engine"]["running"] and st["positions"][0]["unrealised_pnl"] == 25.0
    assert st["today_by_strategy"]["ema_segment"]["entries"] == 1 and st["errors_today"] == 1
    assert st["running_strategies"]["ema_segment"]["armed"] == 1
    sig = next(a for a in st["accounts"] if a["mode"] == "signal")
    assert sig["sizing_balance"] == 1000 and sig["margin_used"] == 300 and sig["open_positions"] == 1
    mp = st["manual_positions"][0]
    assert mp["side"] == "Short" and mp["unrealised_pnl"] == pytest.approx((60500 - 61000) * -20 * 0.001)
    assert "user_id" not in mp


def test_commands_need_fresh_heartbeat(env):
    c, s = env["client"], env["store"]
    assert c.post("/api/live/command", json={"type": "pause_all"}).status_code == 409
    _heartbeat(s, age_sec=120)
    assert c.post("/api/live/command", json={"type": "pause_all"}).status_code == 409
    _heartbeat(s)
    assert c.post("/api/live/command", json={"type": "pause_all"}).status_code == 200
    assert c.post("/api/live/command", json={"type": "pause_strategy", "strategy": "nope"}).status_code == 422
    assert c.post("/api/live/command", json={"type": "close_position", "strategy": "ema_segment"}).status_code == 422
    assert c.post("/api/live/command", json={"type": "rm_rf"}).status_code == 422
    r = c.post("/api/live/command", json={"type": "close_position", "strategy": "ema_segment", "symbol": "BTCUSD"})
    assert r.status_code == 200
    pending = s.pending_commands()
    assert [p["type"] for p in pending] == ["pause_all", "close_position"]
    assert json.loads(pending[1]["payload"]) == {"strategy": "ema_segment", "symbol": "BTCUSD"}


def test_live_config_live_needs_confirm(env):
    c, path, s = env["client"], env["live_cfg"], env["store"]
    r = c.put("/api/live/config", json={"strategy": "ema_segment", "execution": "live"})
    assert r.status_code == 422 and "confirm" in r.json()["detail"]
    assert json.loads(path.read_text())["strategies"]["ema_segment"]["execution"] == "signal"
    r = c.put("/api/live/config", json={"strategy": "ema_segment", "execution": "paper"})
    assert r.status_code == 200 and any("DeltaTestnet" in w for w in r.json()["warnings"])
    r = c.put("/api/live/config", json={"strategy": "ema_segment", "execution": "live", "confirm": True})
    assert r.status_code == 200
    assert json.loads(path.read_text())["strategies"]["ema_segment"]["execution"] == "live"
    assert [e["kind"] for e in s.events(5)][:2] == ["config", "config"]
    assert c.put("/api/live/config", json={"strategy": "nope", "execution": "signal"}).status_code == 422
    assert c.put("/api/live/config", json={"strategy": "ema_segment", "execution": "yolo"}).status_code == 422


def test_risk_validate_dry_run_save_audit_repin(env):
    c, sb = env["client"], env["sandbox"]
    master = sb / "master_risk_config.json"
    before = master.read_text()
    snap = c.get("/api/risk").json()
    assert [a["account"] for a in snap["accounts"]] == ["master", "ClientA"] and not snap["missing"]
    m0 = snap["accounts"][0]
    assert m0["allocation_mode"] == "shared" and m0["strategies"][0]["allocation"]["status"] == "not_pinned"
    assert m0["strategies"][0]["allocation"]["implied_value"] == pytest.approx(900)
    assert snap["known_strategies"] == ["ema_pullback", "ema_segment"]

    bad = c.put("/api/risk/master", json={"strategies": {"ema_segment": {"risk_pct_per_trade": 5, "max_leverage": 500}},
                                          "limits": {"max_trades_per_day": 1.5}})
    assert bad.status_code == 422 and len(bad.json()["errors"]) == 3
    assert c.put("/api/risk/master", json={"enabled_strategies": ["ghost"]}).status_code == 422
    assert c.put("/api/risk/nobody", json={}).status_code == 404

    dry = c.put("/api/risk/master", json={"balance": 2000, "strategies": {"ema_segment": {"risk_pct_per_trade": 0.03}},
                                          "dry_run": True}).json()
    assert {d["path"] for d in dry["diff"]} == {"account_balance", "strategies.ema_segment.risk_pct_per_trade"}
    assert any("above 2%" in w for w in dry["warnings"]) and master.read_text() == before

    # shared mode: re-pinning a strategy re-pins the account's one pool (once, even if asked twice)
    saved = c.put("/api/risk/master", json={"balance": 2000, "repin": ["ema_segment", "shared_pool"]}).json()
    assert json.loads(master.read_text())["master"]["account_balance"] == 2000
    assert (sb / "master_risk_config.json.bak").read_text() == before
    assert len(saved["repinned"]) == 1 and saved["repinned"][0]["new"] == pytest.approx(1800)
    alloc = saved["snapshot"]["accounts"][0]["strategies"][0]["allocation"]
    assert alloc["status"] == "pinned" and alloc["pinned_value"] == pytest.approx(1800)
    audit = [json.loads(l) for l in (sb / "risk_config_audit.jsonl").read_text().splitlines()]
    assert [a["path"] for a in audit] == ["account_balance", "repin.shared_pool"]
    assert saved["snapshot"]["audit"][0]["action"] == "repin"

    c.put("/api/risk/master", json={"balance": 3000})
    drift = c.get("/api/risk").json()["accounts"][0]
    assert drift["strategies"][0]["allocation"]["status"] == "drift" and drift["drift"]
    r = c.post("/api/risk/master/ema_segment/repin").json()
    assert r["repinned"]["old"] == pytest.approx(1800) and r["repinned"]["new"] == pytest.approx(2700)
    pool = next(a for a in r["snapshot"]["accounts"] if a["account"] == "master")["pool"]
    assert pool["resets"] == 1 and pool["balance_at_set"] == 3000
    assert c.post("/api/risk/master/ghost/repin").status_code == 404
