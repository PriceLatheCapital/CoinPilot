"""Project-wide constants. No secrets here.

Every timestamp is stored in UTC. Asia/Kolkata is only used for display.
Run all commands from this folder (the inner CoinPilot package dir).
"""

from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent.parent

STORAGE_TZ = "UTC"
DISPLAY_TZ = "Asia/Kolkata"

# 1-minute history (parquet) written by shared/data_fetcher. Same files feed
# the backtest and the live engine, so both see identical bars.
MARKET_DATA_DIR = PACKAGE_DIR / "live_data" / "market"

STRATEGIES_DATA_DIR = PACKAGE_DIR / "strategies_data"
LIVE_DATA_DIR = PACKAGE_DIR / "live_data"
LOGS_DIR = PACKAGE_DIR / "logs"
CONFIG_DIR = PACKAGE_DIR / "config_files"
ACCOUNTS_DIR = CONFIG_DIR / "accounts"
STATE_DIR = PACKAGE_DIR / "client_manager" / "state"

LIVE_DB_PATH = LIVE_DATA_DIR / "live.db"
LIVE_CONFIG_PATH = CONFIG_DIR / "live_config.json"
TELEGRAM_CONFIG_PATH = CONFIG_DIR / "telegram_config.json"
CAPITAL_ALLOCATION_STATE_PATH = STATE_DIR / "capital_allocation_state.json"
LIVE_CAPITAL_STATE_PATH = LIVE_DATA_DIR / "live_capital_state.json"

RISK_FREE_RATE = 0.0
# Delta India settles in USD. Display-only conversion; never used for sizing.
USD_INR_DISPLAY_RATE = 85.0
