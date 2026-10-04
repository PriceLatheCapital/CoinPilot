"""Risk/capital config. Same shape for master and clients, different files.
Master is sized through exactly the same mechanism as any client."""

from config_files.project_config import ACCOUNTS_DIR
from shared.risk_core.account_limits import AccountLimits, LIMIT_KEYS
from shared.risk_core.risk_profile import RiskProfile
from shared.utils.state_manager import load_json

CLIENT_RISK_CONFIG_PATH = ACCOUNTS_DIR / "client_risk_config.json"
MASTER_RISK_CONFIG_PATH = ACCOUNTS_DIR / "master_risk_config.json"


def risk_config_path_for(account_id):
    return MASTER_RISK_CONFIG_PATH if account_id in ("master", "master_paper", "signals") else CLIENT_RISK_CONFIG_PATH


def load_account_risk_entry(account_id, path=CLIENT_RISK_CONFIG_PATH):
    all_cfg = load_json(path, None)
    if all_cfg is None:
        raise FileNotFoundError(f"{path} not found. Copy the matching .example.json and edit it.")
    if account_id not in all_cfg:
        raise KeyError(f"No risk config for '{account_id}' in {path}")
    return all_cfg[account_id]


def get_account_balance(account_id, path=CLIENT_RISK_CONFIG_PATH):
    return float(load_account_risk_entry(account_id, path)["account_balance"])


def get_enabled_strategies(account_id, path=CLIENT_RISK_CONFIG_PATH):
    return load_account_risk_entry(account_id, path).get("enabled_strategies", [])


def get_allocation_mode(account_id, path=CLIENT_RISK_CONFIG_PATH):
    """(mode, shared_capital_pct); mode in fixed|shared, default fixed."""
    entry = load_account_risk_entry(account_id, path)
    mode = entry.get("allocation_mode", "fixed")
    if mode not in ("fixed", "shared"):
        raise ValueError(f"'{account_id}': allocation_mode must be 'fixed' or 'shared', got '{mode}' in {path}")
    return mode, float(entry.get("shared_capital_pct", 1.0))


def load_risk_profile(account_id, strategy_id, path=CLIENT_RISK_CONFIG_PATH) -> RiskProfile:
    """KeyError if the strategy has no entry -- never silently default."""
    entry = load_account_risk_entry(account_id, path)
    strategies = entry.get("strategies", {})
    if strategy_id not in strategies:
        raise KeyError(f"No risk config for '{account_id}' / strategy '{strategy_id}' in {path}")
    s = strategies[strategy_id]
    return RiskProfile(
        capital_allocation_pct=s["capital_allocation_pct"],
        risk_pct_per_trade=s["risk_pct_per_trade"],
        max_risk_per_trade_abs=s.get("max_risk_per_trade_abs"),
        max_open_positions=s.get("max_open_positions", 1),
        max_leverage=s.get("max_leverage", 1),
        max_loss_per_day_pct=s.get("max_loss_per_day_pct"),
        max_profit_per_day_pct=s.get("max_profit_per_day_pct"),
        max_trades_per_day=s.get("max_trades_per_day"),
        max_exposure_per_underlying_pct=s.get("max_exposure_per_underlying_pct"),
        max_total_exposure_pct=s.get("max_total_exposure_pct"),
        max_drawdown_pct_pause=s.get("max_drawdown_pct_pause"),
        consecutive_loss_pause=s.get("consecutive_loss_pause"),
    )


def load_account_limits(account_id, path=CLIENT_RISK_CONFIG_PATH) -> AccountLimits:
    block = load_account_risk_entry(account_id, path).get("account_limits") or {}
    return AccountLimits(**{k: block.get(k) for k in LIMIT_KEYS})
