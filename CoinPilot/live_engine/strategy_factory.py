"""Builds each strategy EXACTLY the same way for the backtest and the live
engine: same class, same deep-copied config, same context managers."""

import copy

from config_files.project_config import CONFIG_DIR
from shared.utils.state_manager import load_json

from strategies.ema_segment.ema_segment import EmaSegmentStrategy
from strategies.ema_segment.ema_segment_config import ema_segment_config_dict

STRATEGY_OVERRIDES_PATH = CONFIG_DIR / "strategy_overrides.json"

REGISTRY = {
    "ema_segment": (EmaSegmentStrategy, ema_segment_config_dict),
}


def load_strategy_config(strategy_id):
    """The strategy's <name>_config.py dict, with config_files/strategy_overrides.json
    (written by tools/migrate_env.py, optional) merged per symbol on top."""
    cls, cfg = REGISTRY[strategy_id]
    cfg = copy.deepcopy(cfg)
    over = load_json(STRATEGY_OVERRIDES_PATH, {}).get(strategy_id, {})
    for key, val in over.items():
        if isinstance(val, dict) and isinstance(cfg.get(key), dict):
            cfg[key].update(val)
        else:
            cfg[key] = val
    return cls, cfg


def build_strategy(strategy_id, order_manager, contexts):
    cls, cfg = load_strategy_config(strategy_id)
    symbols = [s for s in contexts if s in cfg]
    return cls(strategy_id, order_manager, {s: contexts[s] for s in symbols}, cfg)
