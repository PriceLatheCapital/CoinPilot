"""Builds each strategy EXACTLY the same way for the backtest and the live
engine: same class, same deep-copied config, same context managers."""

import copy

from config_files.project_config import CONFIG_DIR
from shared.utils.state_manager import load_json

from strategies.ema_pullback.ema_pullback import EmaPullbackStrategy
from strategies.ema_pullback.ema_pullback_config import ema_pullback_config_dict
from strategies.ema_segment.ema_segment import EmaSegmentStrategy
from strategies.ema_segment.ema_segment_config import ema_segment_config_dict

STRATEGY_OVERRIDES_PATH = CONFIG_DIR / "strategy_overrides.json"

REGISTRY = {
    "ema_segment": (EmaSegmentStrategy, ema_segment_config_dict),
    "ema_pullback": (EmaPullbackStrategy, ema_pullback_config_dict),   # research only, not in live_config
}


def _merge(cfg, over):
    for key, val in (over or {}).items():
        if isinstance(val, dict) and isinstance(cfg.get(key), dict):
            cfg[key].update(val)
        else:
            cfg[key] = val
    return cfg


def load_strategy_config(strategy_id, overrides=None):
    """The strategy's <name>_config.py dict, with config_files/strategy_overrides.json
    (written by tools/migrate_env.py, optional) merged per symbol on top, then
    `overrides` (backtests / notebooks only -- the live engine never passes any)."""
    cls, cfg = REGISTRY[strategy_id]
    cfg = copy.deepcopy(cfg)
    _merge(cfg, load_json(STRATEGY_OVERRIDES_PATH, {}).get(strategy_id, {}))
    _merge(cfg, copy.deepcopy(overrides))
    return cls, cfg


def build_strategy(strategy_id, order_manager, contexts, overrides=None):
    cls, cfg = load_strategy_config(strategy_id, overrides)
    symbols = [s for s in contexts if s in cfg]
    return cls(strategy_id, order_manager, {s: contexts[s] for s in symbols}, cfg)
