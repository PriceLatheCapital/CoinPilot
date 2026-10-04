"""Broker/auth credentials only. Nothing risk-related lives here.

MASTER can hold several environments at once with one `active_broker`
switch (DeltaTestnet / DeltaProduction / BackTester). A CLIENT has exactly
one broker connection.
"""

from config_files.project_config import ACCOUNTS_DIR
from shared.utils.state_manager import load_json

CLIENT_CREDENTIALS_PATH = ACCOUNTS_DIR / "client_credentials.json"
MASTER_CREDENTIALS_PATH = ACCOUNTS_DIR / "master_credentials.json"

VALID_BROKERS = ("DeltaTestnet", "DeltaProduction", "BackTester")


def load_account_credentials(account_id, path=CLIENT_CREDENTIALS_PATH):
    """{"broker", "live", "broker_credentials"} for one CLIENT. KeyError if missing."""
    all_creds = load_json(path, {})
    if account_id not in all_creds:
        raise KeyError(f"No credentials configured for '{account_id}' in {path}")
    entry = all_creds[account_id]
    if entry.get("broker") not in VALID_BROKERS:
        raise ValueError(f"'{account_id}': broker must be one of {VALID_BROKERS}, got {entry.get('broker')!r}")
    return entry


def load_master_broker_credentials(path=MASTER_CREDENTIALS_PATH):
    """(active_broker, credentials) for master's CURRENTLY ACTIVE broker."""
    all_creds = load_json(path, None)
    if all_creds is None:
        raise FileNotFoundError(
            f"{path} not found. Copy master_credentials.example.json to master_credentials.json "
            f"(or run: python -m tools.migrate_env) and fill in your keys.")
    master = all_creds["master"]
    active = master["active_broker"]
    if active not in VALID_BROKERS:
        raise ValueError(f"master active_broker must be one of {VALID_BROKERS}, got {active!r}")
    return active, master.get("broker_options", {}).get(active, {})


def load_master_broker_options(path=MASTER_CREDENTIALS_PATH):
    """Every environment master has keys for (used for paper=testnet next to live=production)."""
    return load_json(path, {}).get("master", {}).get("broker_options", {})


def account_names(path=CLIENT_CREDENTIALS_PATH):
    """Names only -- the dashboard never reads secrets."""
    return list(load_json(path, {}).keys())
