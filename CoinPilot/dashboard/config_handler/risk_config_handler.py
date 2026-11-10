"""Risk & Allocation editor behind the dashboard.

Edits ONLY the two risk config files (master / client) and the pinned-allocation
state. Never credentials, never strategy configs, never live_config.json.

Every save: validate -> merge -> warnings -> (dry_run: return the diff, write
nothing) -> atomic write with .bak -> one audit row per changed field -> optional
re-pin. Saved changes apply on the next engine / backtest start.

COINPILOT_RISK_SANDBOX=<dir> points every path at a copy (tests, experiments):
<dir>/master_risk_config.json, client_risk_config.json,
capital_allocation_state.json, risk_config_audit.jsonl.
"""

import copy
import datetime as dt
import json
import os
from pathlib import Path

from client_manager.loaders.account_risk_loader import CLIENT_RISK_CONFIG_PATH, MASTER_RISK_CONFIG_PATH
from config_files.project_config import CAPITAL_ALLOCATION_STATE_PATH, LIVE_CAPITAL_STATE_PATH, STATE_DIR
from shared.risk_core.account_limits import LIMIT_KEYS
from shared.risk_core.capital_allocation import CapitalAllocationManager
from shared.utils.state_manager import load_json, save_json_atomic

MAX_LEVERAGE = 100
RISK_PER_TRADE_WARN = 0.02

# key, label, kind, required, enforced, core, help -- drives validation AND the form
FIELDS = [
    dict(key="capital_allocation_pct", label="Capital allocation", kind="pct", required=True, enforced=True, core=True,
         help="Share of the account (fixed mode) or of the shared pool (shared mode) this strategy may use."),
    dict(key="risk_pct_per_trade", label="Risk per trade", kind="pct", required=True, enforced=True, core=True,
         help="Loss at the stop as a share of the strategy's usable capital. Risk = |entry - stop| x contracts x contract value."),
    dict(key="max_leverage", label="Max leverage", kind="leverage", required=True, enforced=True, core=True,
         help="Never exceeded on any order. Changes how much margin is locked, not how much is lost at the stop."),
    dict(key="max_open_positions", label="Max open positions", kind="int", required=False, enforced=True, core=True,
         help="Open positions this strategy may hold at once."),
    dict(key="max_risk_per_trade_abs", label="Max risk per trade (USD)", kind="money", required=False, enforced=True,
         core=True, help="Hard cap on the loss at the stop, in USD. The account cap (if set) wins when lower."),
    dict(key="max_loss_per_day_pct", label="Max loss per day", kind="pct", required=False, enforced=True, core=False,
         help="New entries stop for the day once realised loss reaches this share of allocated capital."),
    dict(key="max_profit_per_day_pct", label="Max profit per day", kind="pct", required=False, enforced=True, core=False,
         help="New entries stop for the day once realised profit reaches this share of allocated capital."),
    dict(key="max_trades_per_day", label="Max trades per day", kind="int", required=False, enforced=True, core=False,
         help="Entries per trading day (day starts at trading_day_reset_utc)."),
    dict(key="max_exposure_per_underlying_pct", label="Max exposure per underlying", kind="pct", required=False,
         enforced=True, core=False, help="Measured on NOTIONAL (price x contracts x contract value). Size shrinks to fit."),
    dict(key="max_total_exposure_pct", label="Max total exposure", kind="pct", required=False, enforced=True, core=False,
         help="Measured on NOTIONAL across all positions of this strategy. Size shrinks to fit."),
    dict(key="max_drawdown_pct_pause", label="Drawdown pause", kind="pct", required=False, enforced=True, core=False,
         help="Pause new entries once drawdown from the PnL peak reaches this share of allocated capital."),
    dict(key="consecutive_loss_pause", label="Consecutive-loss pause", kind="int", required=False, enforced=True,
         core=False, help="Pause new entries after this many losing trades in a row."),
]
FIELD_BY_KEY = {f["key"]: f for f in FIELDS}

ACCOUNT_FIELDS = [
    dict(key="max_open_positions", label="Max open positions", kind="int",
         help="Across every strategy of the account."),
    dict(key="max_risk_per_trade_abs", label="Max risk per trade (USD)", kind="money",
         help="Caps every strategy's own cap (the lower one wins)."),
    dict(key="max_loss_per_day_pct", label="Max loss per day", kind="pct",
         help="Measured against the account's STARTING capital, all strategies together."),
    dict(key="max_profit_per_day_pct", label="Max profit per day", kind="pct",
         help="Measured against the account's STARTING capital, all strategies together."),
    dict(key="max_trades_per_day", label="Max trades per day", kind="int", help="Entries across all strategies."),
    dict(key="max_exposure_per_underlying_pct", label="Max exposure per underlying", kind="pct",
         help="NOTIONAL per underlying vs starting capital. Size shrinks to fit."),
    dict(key="max_total_exposure_pct", label="Max total exposure", kind="pct",
         help="NOTIONAL across the account vs starting capital. Size shrinks to fit."),
    dict(key="max_drawdown_pct_pause", label="Drawdown pause", kind="pct",
         help="Pause the whole account once drawdown reaches this share of starting capital."),
    dict(key="consecutive_loss_pause", label="Consecutive-loss pause", kind="int",
         help="Pause the whole account after this many losing trades in a row."),
]
ACCOUNT_FIELD_BY_KEY = {f["key"]: f for f in ACCOUNT_FIELDS}
assert set(ACCOUNT_FIELD_BY_KEY) == set(LIMIT_KEYS)


class RiskConfigError(Exception):
    def __init__(self, errors):
        super().__init__("; ".join(errors))
        self.errors = errors


def _sandbox():
    d = os.environ.get("COINPILOT_RISK_SANDBOX")
    return Path(d) if d else None


def paths():
    sb = _sandbox()
    if sb:
        return {"master": sb / "master_risk_config.json", "client": sb / "client_risk_config.json",
                "state": sb / "capital_allocation_state.json", "audit": sb / "risk_config_audit.jsonl",
                "live_state": sb / "live_capital_state.json"}
    return {"master": MASTER_RISK_CONFIG_PATH, "client": CLIENT_RISK_CONFIG_PATH,
            "state": CAPITAL_ALLOCATION_STATE_PATH, "audit": STATE_DIR / "risk_config_audit.jsonl",
            "live_state": LIVE_CAPITAL_STATE_PATH}


def _now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def _file_for(account):
    p = paths()
    master = load_json(p["master"], {})
    if account in master:
        return p["master"]
    if account in load_json(p["client"], {}):
        return p["client"]
    raise KeyError(f"unknown account '{account}'")


# ------------------------------------------------------------------ validation
def _check(kind, key, value, required, errors, where):
    if value is None:
        if required:
            errors.append(f"{where}{key}: required")
        return None
    if isinstance(value, bool):
        errors.append(f"{where}{key}: must be a number")
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        errors.append(f"{where}{key}: must be a number")
        return None
    if v != v:
        errors.append(f"{where}{key}: must be a number")
        return None
    if kind == "pct" and not (0 < v <= 1):
        errors.append(f"{where}{key}: must be a fraction in (0, 1] -- 0.01 means 1%")
    elif kind == "int":
        if v != int(v) or v < 1:
            errors.append(f"{where}{key}: must be a whole number >= 1")
        return int(v)
    elif kind == "money" and v <= 0:
        errors.append(f"{where}{key}: must be > 0")
    elif kind == "leverage" and not (1 <= v <= MAX_LEVERAGE):
        errors.append(f"{where}{key}: must be between 1 and {MAX_LEVERAGE}")
    return v


def validate_entry(entry):
    """Validates one account's full entry in place (numbers normalised). Returns (errors, warnings)."""
    errors, warnings = [], []
    entry["account_balance"] = _check("money", "account_balance", entry.get("account_balance"), True, errors, "")
    mode = entry.get("allocation_mode", "fixed")
    if mode not in ("fixed", "shared"):
        errors.append("allocation_mode: must be 'fixed' or 'shared'")
    entry["shared_capital_pct"] = _check("pct", "shared_capital_pct", entry.get("shared_capital_pct", 1.0), True,
                                         errors, "")
    strategies = entry.get("strategies") or {}
    enabled = entry.get("enabled_strategies") or []
    if not isinstance(enabled, list) or not all(isinstance(s, str) for s in enabled):
        errors.append("enabled_strategies: must be a list of strategy ids")
        enabled = []
    for sid in enabled:
        if sid not in strategies:
            errors.append(f"enabled_strategies: '{sid}' has no strategies.{sid} block (sizing would refuse to start)")
    limits = entry.get("account_limits") or {}
    for k in list(limits):
        if k not in ACCOUNT_FIELD_BY_KEY:
            errors.append(f"account_limits.{k}: unknown field")
            continue
        limits[k] = _check(ACCOUNT_FIELD_BY_KEY[k]["kind"], k, limits[k], False, errors, "account_limits.")
    for sid, s in strategies.items():
        for k in list(s):
            if k not in FIELD_BY_KEY:
                errors.append(f"strategies.{sid}.{k}: unknown field")
        for f in FIELDS:
            s[f["key"]] = _check(f["kind"], f["key"], s.get(f["key"]), f["required"], errors, f"strategies.{sid}.")
        rpt = s.get("risk_pct_per_trade")
        if isinstance(rpt, float) and rpt > RISK_PER_TRADE_WARN:
            warnings.append(f"{sid}: risk per trade {rpt:.1%} is above {RISK_PER_TRADE_WARN:.0%}")
        lev = s.get("max_leverage")
        if isinstance(lev, float) and lev > 25:
            warnings.append(f"{sid}: max leverage {lev:g}x -- liquidation sits {100 / lev:.1f}% from entry")
    if mode == "fixed":
        total = sum(float(strategies[s].get("capital_allocation_pct") or 0) for s in enabled if s in strategies)
        if total > 1 + 1e-9:
            warnings.append(f"fixed mode: enabled strategies allocate {total:.0%} of the balance (> 100%)")
    return errors, warnings


# ------------------------------------------------------------------ diff / audit
def _diff(account, old, new, prefix=""):
    rows = []
    keys = sorted(set(old or {}) | set(new or {}))
    for k in keys:
        a, b = (old or {}).get(k), (new or {}).get(k)
        path = f"{prefix}{k}"
        if isinstance(a, dict) or isinstance(b, dict):
            rows += _diff(account, a or {}, b or {}, path + ".")
        elif a != b:
            rows.append({"account": account, "path": path, "old": a, "new": b})
    return rows


def _append_audit(rows):
    if not rows:
        return
    p = paths()["audit"]
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, default=str) + "\n")


def audit_tail(n=50):
    p = paths()["audit"]
    if not p.exists():
        return []
    lines = p.read_text(encoding="utf-8").splitlines()[-n:]
    out = []
    for line in reversed(lines):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        parts = str(r.get("path", "")).split(".")
        if parts[0] == "strategies" and len(parts) >= 3:
            r.update(strategy=parts[1], field=parts[2], action="edit")
        elif parts[0] == "repin":
            r.update(strategy=None if parts[-1] == "shared_pool" else parts[-1], field="pinned allocation", action="repin")
        elif parts[0] == "account_limits":
            r.update(strategy=None, field=r["path"], action="edit")
        else:
            r.update(strategy=None, field=parts[0], action="edit")
        out.append(r)
    return out


# ------------------------------------------------------------------ snapshot
def _pin(entry):
    if not entry:
        return None
    return {"value": entry.get("value"), "pct_of_balance": entry.get("pct_of_balance"),
            "balance_at_set": entry.get("balance_at_set"), "set_at": entry.get("set_at"),
            "resets": len(entry.get("history") or []), "history": (entry.get("history") or [])[-5:]}


def _account_view(account, kind, entry, state):
    """One account as the Risk page draws it. Allocated capital per strategy:
    fixed  -> its own pinned slice (capital_allocation_pct x balance)
    shared -> capital_allocation_pct x the account's pinned pool (shared_capital_pct x balance)"""
    bal = entry.get("account_balance")
    mode = entry.get("allocation_mode", "fixed")
    shared_pct = float(entry.get("shared_capital_pct", 1.0) or 1.0)
    pool = _pin(state.get(CapitalAllocationManager.shared_pool_key(account)))
    enabled = entry.get("enabled_strategies") or []
    strategies, drift = [], []
    if mode == "shared" and pool and bal is not None and pool["balance_at_set"] != bal:
        drift.append(f"pool was pinned on balance {pool['balance_at_set']}, config now says {bal}")
    for sid, cfg in (entry.get("strategies") or {}).items():
        pct = float(cfg.get("capital_allocation_pct") or 0)
        if mode == "shared":
            implied = pct * shared_pct * float(bal or 0)
            pinned = pct * pool["value"] if pool else None
            alloc = {"pinned_value": pinned, "pinned_at": pool and pool["set_at"], "resets": pool["resets"] if pool else 0,
                     "history": pool["history"] if pool else [], "balance_at_set": pool and pool["balance_at_set"],
                     "repin_target": "shared_pool"}
        else:
            p = _pin(state.get(CapitalAllocationManager.allocation_key(account, sid)))
            implied = pct * float(bal or 0)
            alloc = {"pinned_value": p and p["value"], "pinned_at": p and p["set_at"], "resets": p["resets"] if p else 0,
                     "history": p["history"] if p else [], "balance_at_set": p and p["balance_at_set"],
                     "repin_target": sid}
            if p and bal is not None and p["balance_at_set"] != bal:
                drift.append(f"{sid} was pinned on balance {p['balance_at_set']}, config now says {bal}")
        alloc["implied_value"] = implied
        alloc["status"] = "not_pinned" if alloc["pinned_value"] is None else (
            "pinned" if abs(alloc["pinned_value"] - implied) <= 0.005 else "drift")
        strategies.append({"strategy": sid, "enabled": sid in enabled,
                           "settings": {f["key"]: cfg.get(f["key"]) for f in FIELDS}, "allocation": alloc})
    limits = entry.get("account_limits") or {}
    return {"account": account, "kind": kind, "balance": bal, "allocation_mode": mode, "shared_capital_pct": shared_pct,
            "enabled_strategies": enabled, "limits": {k: limits.get(k) for k in LIMIT_KEYS},
            "strategies": strategies, "pool": pool,
            "starting_capital": _pin(state.get(CapitalAllocationManager.starting_capital_key(account))), "drift": drift}


def known_strategies():
    root = Path(__file__).resolve().parents[2] / "strategies"
    return sorted(p.name for p in root.iterdir() if p.is_dir() and (p / "__init__.py").exists())


def snapshot():
    p = paths()
    state = load_json(p["state"], {})
    accounts, missing = [], []
    for kind in ("master", "client"):
        if not Path(p[kind]).exists():
            missing.append({"kind": kind, "path": str(p[kind]),
                            "hint": f"copy {Path(p[kind]).stem}.example.json to {Path(p[kind]).name} (or run tools.migrate_env)"})
            continue
        for acc, entry in load_json(p[kind], {}).items():
            accounts.append(_account_view(acc, kind, entry, state))
    live_pools = {k.replace("__shared_pool__allocated_capital", ""): {kk: v.get(kk) for kk in
                                                                     ("value", "pct_of_balance", "balance_at_set", "set_at")}
                  for k, v in load_json(p["live_state"], {}).items() if k.endswith("__shared_pool__allocated_capital")}
    return {"fields": FIELDS, "account_fields": ACCOUNT_FIELDS, "accounts": accounts, "missing": missing,
            "known_strategies": known_strategies(), "live_pools": live_pools, "audit": audit_tail(),
            "sandbox": str(_sandbox()) if _sandbox() else None,
            "note": "Saved changes apply on the next engine / backtest start. The live engine re-pins each book's "
                    "pool daily from the broker balance (signal book: account_balance)."}


# ------------------------------------------------------------------ save / repin
def update_account(account, body):
    """body: {balance?, allocation_mode?, shared_capital_pct?, enabled_strategies?,
    strategies?: {sid: {field: value}}, limits?: {field: value}, repin?: [sid | 'shared_pool'], dry_run?}"""
    path = _file_for(account)
    all_cfg = load_json(path, {})
    old = all_cfg[account]
    new = copy.deepcopy(old)
    errors = []
    if "balance" in body and body["balance"] is not None:
        new["account_balance"] = body["balance"]
    for k in ("allocation_mode", "shared_capital_pct", "enabled_strategies"):
        if k in body and body[k] is not None:
            new[k] = body[k]
    for sid, changes in (body.get("strategies") or {}).items():
        if not isinstance(changes, dict):
            errors.append(f"strategies.{sid}: must be an object")
            continue
        new.setdefault("strategies", {}).setdefault(sid, {}).update(changes)
    if body.get("limits"):
        new.setdefault("account_limits", {}).update(body["limits"])
    v_errors, warnings = validate_entry(new)
    errors += v_errors
    repin = list(body.get("repin") or [])
    for r in repin:
        if r != "shared_pool" and r not in (new.get("strategies") or {}):
            errors.append(f"repin: unknown target '{r}'")
    if errors:
        raise RiskConfigError(errors)
    diff = _diff(account, old, new)
    result = {"account": account, "diff": diff, "warnings": warnings, "dry_run": bool(body.get("dry_run")),
              "repinned": []}
    if body.get("dry_run"):
        return result
    if diff:
        all_cfg[account] = new
        save_json_atomic(path, all_cfg, backup=True)
        ts = _now()
        _append_audit([dict(r, ts=ts, file=Path(path).name, source="dashboard") for r in diff])
    shared = new.get("allocation_mode") == "shared"
    for r in dict.fromkeys("shared_pool" if shared else r for r in repin):
        result["repinned"].append(repin_account(account, r))
    result["snapshot"] = snapshot()
    return result


def repin_account(account, target):
    """Explicit re-pin of the backtest/runtime allocation state from the configured balance.
    target: a strategy id (fixed mode slice) or 'shared_pool'. History is kept."""
    path = _file_for(account)
    entry = load_json(path, {})[account]
    bal = float(entry["account_balance"])
    cam = CapitalAllocationManager(paths()["state"])
    if entry.get("allocation_mode") == "shared" and target in (entry.get("strategies") or {}):
        target = "shared_pool"           # shared mode: a strategy's allocation is a share of the one pool
    if target == "shared_pool":
        key, pct = CapitalAllocationManager.shared_pool_key(account), float(entry.get("shared_capital_pct", 1.0))
    else:
        s = (entry.get("strategies") or {}).get(target)
        if s is None:
            raise KeyError(f"no strategy '{target}' for '{account}'")
        key, pct = CapitalAllocationManager.allocation_key(account, target), float(s["capital_allocation_pct"])
    old = cam.get_pinned_value(key)
    new = cam.reset(key, bal, pct)
    _append_audit([{"ts": _now(), "account": account, "path": f"repin.{target}", "old": old, "new": new,
                    "file": Path(paths()["state"]).name, "source": "dashboard"}])
    return {"target": target, "key": key, "old": old, "new": new}
