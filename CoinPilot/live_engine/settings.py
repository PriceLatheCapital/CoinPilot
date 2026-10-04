"""live_config.json (engine settings) + shared paths.

The engine re-reads the file while running, so a dashboard toggle applies to
the next ENTRY without a restart. Only the dashboard or a human writes it.

  strategies.<id>.enabled     run this strategy (read at start)
  strategies.<id>.execution   signal | paper | live  (applies to the next entry;
                              an open position keeps the mode it opened in)
                              signal = no order, simulated fill, Telegram only
                              paper  = real order on Delta TESTNET
                              live   = real order on Delta PRODUCTION
  telegram_signals            entries/exits to the signals chat (no sizes or PnL)
  telegram_alerts             rejections, errors, feed, dashboard actions
  sizing_capital_override     null -> size off the broker's available balance
                              (signal mode: master's account_balance); number -> that
  max_signal_age_minutes      safety net: never act on a 1m bar older than this
  trading_day_reset_utc       where a "day" starts for daily limits / summaries
"""

import copy
import datetime as dt
import os
from pathlib import Path

from config_files.project_config import LIVE_CONFIG_PATH
from shared.utils.state_manager import load_json, save_json_atomic

EXECUTION_MODES = ("signal", "paper", "live")

DEFAULTS = {
    "account_id": "master",
    "symbols": ["BTCUSD"],
    "strategies": {"ema_segment": {"enabled": True, "execution": "signal"}},
    "telegram_signals": True,
    "telegram_alerts": True,
    "copy_to_clients": False,
    "sizing_capital_override": None,
    "max_contracts_per_order": 1000,
    "order_fill_timeout_sec": 15,
    "flatten_time_utc": None,
    "trading_day_reset_utc": "00:00",
    "history_days": 60,
    "candle_close_delay_seconds": 3,
    "api_lag_seconds": 2,
    "max_signal_age_minutes": 2,
    "feed_stale_alert_sec": 150,
}


def _merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def config_path():
    return Path(os.environ.get("COINPILOT_LIVE_CONFIG", LIVE_CONFIG_PATH))


def load_live_config(path=None):
    return _merge(DEFAULTS, load_json(path or config_path(), {}))


def save_live_config(cfg, path=None):
    save_json_atomic(path or config_path(), cfg, backup=True)


def trading_day(ts, reset_utc="00:00"):
    """The trading day a UTC timestamp belongs to."""
    import pandas as pd
    t = pd.Timestamp(ts)
    t = t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")
    hh, mm = map(int, reset_utc.split(":"))
    return (t - pd.Timedelta(hours=hh, minutes=mm)).date()


class LiveConfig:
    """Cached view of live_config.json, reloaded when the file changes."""

    def __init__(self, path=None, static=None):
        self.path = Path(path) if path else config_path()
        self._static = _merge(DEFAULTS, static) if static is not None else None
        self._mtime = None
        self._cfg = None

    @property
    def data(self):
        if self._static is not None:
            return self._static
        try:
            mtime = self.path.stat().st_mtime
        except FileNotFoundError:
            mtime = None
        if self._cfg is None or mtime != self._mtime:
            self._cfg = load_live_config(self.path)
            self._mtime = mtime
        return self._cfg

    def get(self, key, default=None):
        return self.data.get(key, default)

    def strategy(self, sid):
        return self.data["strategies"].get(sid, {"enabled": False, "execution": "signal"})

    def execution(self, sid):
        mode = self.strategy(sid).get("execution", "signal")
        return mode if mode in EXECUTION_MODES else "signal"

    def enabled_strategies(self):
        return [sid for sid, s in self.data["strategies"].items() if s.get("enabled")]

    def day_of(self, ts):
        return trading_day(ts, self.get("trading_day_reset_utc", "00:00"))
