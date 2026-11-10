"""CoinPilot dashboard: FastAPI + static vanilla-JS frontend (no build step).

Run from this package folder:
    python -m uvicorn dashboard.app.main:app --port 8765
(or run_dashboard.bat from the repo root). OpenAPI docs at /api/docs.

The dashboard never talks to Delta and never reads or returns secrets. It
reads live_data/live.db (written by the engine), live_config.json and the risk
configs; it writes only live_config.json (enable / execution mode), the risk
configs + pinned allocation state, and rows in the store's `commands` table.
"""

import datetime as dt
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import Body, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from client_manager.loaders.account_credentials_loader import CLIENT_CREDENTIALS_PATH, MASTER_CREDENTIALS_PATH
from config_files.project_config import DISPLAY_TZ, USD_INR_DISPLAY_RATE
from dashboard.analytics import metrics
from dashboard.app.serialize import clean
from dashboard.backtest.backtest_source import BacktestSource
from dashboard.config_handler import risk_config_handler as rch
from dashboard.live.live_source import LiveSource
from live_engine.settings import EXECUTION_MODES, LiveConfig, config_path, load_live_config, save_live_config
from live_engine.store import COMMAND_TYPES
from shared.utils.state_manager import load_json

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"

app = FastAPI(title="CoinPilot dashboard", docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json")


def source():
    return LiveSource(cfg=LiveConfig(config_path()))


def sources():
    """mode -> source. Every page runs the same analytics on whichever one is picked."""
    return {"backtest": BacktestSource(), "live": source()}


def _source(mode):
    src = sources().get(mode)
    if src is None:
        raise HTTPException(404, f"unknown mode '{mode}' (backtest | live)")
    return src


def ok(data):
    return JSONResponse(clean(data))


def _credential_names():
    """Which Delta environments / clients have keys configured -- names only, never values."""
    out = {"master_environments": [], "active_broker": None, "clients": []}
    try:
        m = load_json(MASTER_CREDENTIALS_PATH, {}).get("master") or {}
        out["active_broker"] = m.get("active_broker")
        for env, creds in (m.get("broker_options") or {}).items():
            key = str((creds or {}).get("api_key") or "")
            if key and "replace-me" not in key:
                out["master_environments"].append(env)
    except Exception:
        pass
    try:
        out["clients"] = sorted(load_json(CLIENT_CREDENTIALS_PATH, {}))
    except Exception:
        pass
    return out


# ------------------------------------------------------------------ meta / results / accounts
@app.get("/api/meta")
def meta():
    out = {}
    for mode, src in sources().items():
        accounts = src.accounts() if src.available else []
        lo, hi = src.date_bounds()
        out[mode] = {"available": src.available, "message": src.message, "accounts": accounts,
                     "strategies": {a: src.strategies(a) for a in accounts}, "date_from": lo, "date_to": hi,
                     "runs": src.runs()}
    out["app"] = {"credentials": _credential_names(), "display_tz": DISPLAY_TZ, "usd_inr": USD_INR_DISPLAY_RATE,
                  "symbols": load_live_config(config_path()).get("symbols"), "execution_modes": list(EXECUTION_MODES),
                  "command_types": sorted(COMMAND_TYPES), "server_time": dt.datetime.now(dt.timezone.utc)}
    return ok(out)


@app.get("/api/results")
def results(mode: str = "backtest", account: Optional[str] = None, strategy: str = "all", preset: str = "all",
            start: Optional[str] = None, end: Optional[str] = None, basis: str = "capital"):
    if basis not in ("capital", "allocated"):
        raise HTTPException(422, "basis must be 'capital' or 'allocated'")
    src = _source(mode)
    if not src.available:
        return ok({"available": False, "mode": mode, "message": src.message})
    account = account or next(iter(src.accounts()), None)
    trades = src.trades(account, strategy) if account else metrics.closed_trades(None)[0]
    s, e = metrics.resolve_range(trades, preset, start, end, src.anchor_today)
    view = metrics.apply_range(trades, s, e)
    capital = src.capital(account) if account else {}
    return ok({
        "available": True, "mode": mode, "account": account, "strategy": strategy, "basis": basis,
        "range": {"preset": preset, "start": s.date() if s is not None else None, "end": e.date() if e is not None else None},
        "empty": bool(view.empty), "strategies": src.strategies(account) if account else [],
        "stats": metrics.stats(view, capital), "equity": metrics.equity_curve(view, capital, basis),
        "daily": metrics.daily_pnl(view), "monthly": metrics.monthly_pnl(view), "weekday": metrics.weekday_pnl(view),
        "by_strategy": metrics.by_strategy(view, capital), "trades": metrics.trades_table(view),
        "runs": src.runs(account) if account else [],
    })


@app.get("/api/accounts")
def accounts(mode: str = "backtest", preset: str = "all", start: Optional[str] = None, end: Optional[str] = None,
             basis: str = "capital"):
    src = _source(mode)
    if not src.available:
        return ok({"available": False, "mode": mode, "message": src.message, "accounts": []})
    cards = []
    for acct in src.accounts():
        t = src.trades(acct)
        s, e = metrics.resolve_range(t, preset, start, end, src.anchor_today)
        cards.append(metrics.account_card(acct, metrics.apply_range(t, s, e), src.capital(acct), basis))
    return ok({"available": True, "mode": mode, "basis": basis, "accounts": cards})


# ------------------------------------------------------------------ live
@app.get("/api/live/status")
def live_status():
    return ok(source().status())


class Command(BaseModel):
    type: str
    strategy: Optional[str] = None
    symbol: Optional[str] = None


@app.post("/api/live/command")
def live_command(cmd: Command):
    if cmd.type not in COMMAND_TYPES:
        raise HTTPException(422, f"unknown command '{cmd.type}'")
    src = source()
    hb = src.heartbeat()
    if not hb["running"]:
        raise HTTPException(409, "engine is not running (heartbeat stale) -- command not queued")
    running = (src.store.get("status") or {}).get("strategies") or {}
    if cmd.type in ("close_position", "close_strategy", "pause_strategy", "resume_strategy"):
        if cmd.strategy not in running:
            raise HTTPException(422, f"strategy '{cmd.strategy}' is not running in the engine")
    if cmd.type == "close_position" and not cmd.symbol:
        raise HTTPException(422, "close_position needs a symbol")
    payload = {k: v for k, v in cmd.model_dump().items() if k != "type" and v is not None}
    cid = src.store.add_command(cmd.type, payload)
    return ok({"queued": cid, "type": cmd.type, "payload": payload})


class LiveConfigPatch(BaseModel):
    strategy: str
    enabled: Optional[bool] = None
    execution: Optional[str] = None
    confirm: bool = False


@app.put("/api/live/config")
def live_config(patch: LiveConfigPatch):
    cfg = load_live_config(config_path())
    strategies = cfg.setdefault("strategies", {})
    if patch.strategy not in strategies:
        raise HTTPException(422, f"unknown strategy '{patch.strategy}'")
    s = strategies[patch.strategy]
    warnings = []
    if patch.execution is not None:
        if patch.execution not in EXECUTION_MODES:
            raise HTTPException(422, f"execution must be one of {list(EXECUTION_MODES)}")
        if patch.execution == "live" and s.get("execution") != "live" and not patch.confirm:
            raise HTTPException(422, "switching to LIVE (real money on Delta production) needs confirm: true")
        envs = _credential_names()["master_environments"]
        need = {"paper": "DeltaTestnet", "live": "DeltaProduction"}.get(patch.execution)
        if need and need not in envs:
            warnings.append(f"no {need} keys in master_credentials.json -- the engine will reject entries in "
                            f"'{patch.execution}' mode")
        s["execution"] = patch.execution
    if patch.enabled is not None:
        s["enabled"] = patch.enabled
        warnings.append("enable/disable is read when the engine starts -- restart run_live.bat to apply")
    save_live_config(cfg, config_path())
    src = source()
    if src.available and patch.execution is not None:
        src.store.add_event("warning" if patch.execution == "live" else "info", "config",
                            f"{patch.strategy}: new entries now {patch.execution.upper()}", patch.strategy)
    return ok({"strategy": patch.strategy, "config": s, "warnings": warnings,
               "note": "execution applies to the next entry; open positions exit the way they entered"})


# ------------------------------------------------------------------ risk
@app.get("/api/risk")
def risk():
    return ok(rch.snapshot())


@app.put("/api/risk/{account}")
def risk_update(account: str, body: Dict[str, Any] = Body(...)):
    try:
        return ok(rch.update_account(account, body))
    except rch.RiskConfigError as e:
        return JSONResponse({"detail": "validation failed", "errors": e.errors}, status_code=422)
    except KeyError as e:
        raise HTTPException(404, str(e).strip("'\""))


@app.post("/api/risk/{account}/{target}/repin")
def risk_repin(account: str, target: str):
    try:
        res = rch.repin_account(account, target)
    except KeyError as e:
        raise HTTPException(404, str(e).strip("'\""))
    return ok({"repinned": res, "snapshot": rch.snapshot()})


# ------------------------------------------------------------------ frontend
class FreshStaticFiles(StaticFiles):
    """Always revalidate, so a code change shows up on a normal refresh."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


app.mount("/static", FreshStaticFiles(directory=FRONTEND), name="static")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(FRONTEND / "index.html", headers={"Cache-Control": "no-store"})
