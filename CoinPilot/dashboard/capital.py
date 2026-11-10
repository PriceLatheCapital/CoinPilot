"""Capital figures growth % is measured against, per account (read-only).

Backtest runs carry their own (saved with the run). Live books size like master:
  total     -> today's pinned pool basis for that book (live_capital_state.json),
               else master's account_balance
  allocated -> capital_allocation_pct x pool, per strategy
"""

from dashboard.config_handler.risk_config_handler import paths
from live_engine.broker_router import BOOK_ACCOUNTS
from shared.utils.state_manager import load_json


def live_capital(account, capital_state_path):
    entry = (load_json(paths()["master"], {}) or {}).get("master") or {}
    balance = entry.get("account_balance")
    shared_pct = float(entry.get("shared_capital_pct", 1.0)) if entry.get("allocation_mode") == "shared" else 1.0
    pin = load_json(capital_state_path, {}).get(f"{account}__shared_pool__allocated_capital") if account in BOOK_ACCOUNTS.values() else None
    total = (pin or {}).get("balance_at_set") or balance
    pool = (pin or {}).get("value") or ((total or 0) * shared_pct)
    allocated = {sid: float(s.get("capital_allocation_pct") or 0) * pool
                 for sid, s in (entry.get("strategies") or {}).items()} if pool else {}
    return {"total": float(total) if total else None, "allocated": allocated}
