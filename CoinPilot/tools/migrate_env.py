"""One-off: move the old bot's .env settings into the new config files.
Runs on YOUR machine, so keys never leave it. Never overwrites an existing file.

  python -m tools.migrate_env                       (looks for ..\\.env, then ..\\..\\Delta_Trading_Bot\\.env)
  python -m tools.migrate_env C:\\path\\to\\.env

Writes (if missing):
  config_files/accounts/master_credentials.json   Delta keys (DELTA_ENVIRONMENT decides testnet vs production)
  config_files/accounts/master_risk_config.json   from the example, with RISK_PCT_PER_TRADE / LEVERAGE
  config_files/telegram_config.json               TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID
  config_files/strategy_overrides.json            strategy values your .env changed from the defaults
Execution stays 'signal' for every strategy; switch to paper/live yourself.
"""

import json
import sys
from pathlib import Path

from config_files.project_config import ACCOUNTS_DIR, CONFIG_DIR, PACKAGE_DIR, TELEGRAM_CONFIG_PATH
from shared.utils.state_manager import save_json_atomic

STRATEGY_KEYS = {
    "MIN_SEGMENT_MOVE_PCT": ("min_segment_move_pct", float), "MIN_GREEN_CANDLES": ("min_green_candles", int),
    "MIN_RED_CANDLES": ("min_red_candles", int), "BREAKOUT_BUFFER": ("breakout_buffer", float),
    "EMA50_TOLERANCE_POINTS": ("ema50_tolerance_points", float), "SL_EMA5_BUFFER_POINTS": ("sl_ema5_buffer_points", float),
    "LEVERAGE": ("leverage", int),
}


def parse_env(path):
    out = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def write_once(path, data, what):
    if Path(path).exists():
        print(f"  skip  {path.name} already exists")
        return
    save_json_atomic(path, data)
    print(f"  wrote {path.name} ({what})")


def main():
    candidates = [Path(sys.argv[1])] if len(sys.argv) > 1 else [
        PACKAGE_DIR.parent / ".env", PACKAGE_DIR.parent.parent / "Delta_Trading_Bot" / ".env"]
    env_path = next((p for p in candidates if p.exists()), None)
    if env_path is None:
        sys.exit(f"No .env found (looked in {', '.join(map(str, candidates))})")
    env = parse_env(env_path)
    print(f"Reading {env_path}")

    if env.get("DELTA_API_KEY"):
        broker = "DeltaProduction" if env.get("DELTA_ENVIRONMENT", "").endswith("live") else "DeltaTestnet"
        write_once(ACCOUNTS_DIR / "master_credentials.json", {"master": {"active_broker": broker, "broker_options": {
            broker: {"api_key": env["DELTA_API_KEY"], "api_secret": env.get("DELTA_API_SECRET", "")}}}},
            f"{broker} keys from DELTA_ENVIRONMENT={env.get('DELTA_ENVIRONMENT')}")

    risk = json.loads((ACCOUNTS_DIR / "master_risk_config.example.json").read_text())
    strat = risk["master"]["strategies"]["ema_segment"]
    if "RISK_PCT_PER_TRADE" in env:
        strat["risk_pct_per_trade"] = float(env["RISK_PCT_PER_TRADE"]) / 100.0
    if "LEVERAGE" in env:
        strat["max_leverage"] = int(env["LEVERAGE"])
    write_once(ACCOUNTS_DIR / "master_risk_config.json", risk, "edit account_balance to your real capital")

    if env.get("TELEGRAM_BOT_TOKEN"):
        write_once(TELEGRAM_CONFIG_PATH, {"bot_token": env["TELEGRAM_BOT_TOKEN"],
                                          "signals_chat_id": env.get("TELEGRAM_CHAT_ID", ""),
                                          "alerts_chat_id": env.get("TELEGRAM_CHAT_ID", "")}, "same chat for signals and alerts")

    over = {k2: cast(env[k]) for k, (k2, cast) in STRATEGY_KEYS.items() if k in env}
    symbol = env.get("SYMBOL", "BTCUSD")
    if over:
        write_once(CONFIG_DIR / "strategy_overrides.json", {"ema_segment": {symbol: over}}, ", ".join(over))
    if env.get("ORDER_EXECUTION_ENABLED", "").lower() in ("1", "true", "yes", "on"):
        print("  note  the old bot had ORDER_EXECUTION_ENABLED=true; the new engine starts in 'signal' mode. "
              "Set execution to 'paper' in live_config.json after run_check passes.")


if __name__ == "__main__":
    main()
