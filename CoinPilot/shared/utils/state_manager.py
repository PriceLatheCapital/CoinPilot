"""JSON load/save helpers. Every write is atomic (temp file + os.replace) so a
reader (the engine, the dashboard) never sees a half-written file."""

import json
import os
import shutil
import tempfile
from pathlib import Path


def _default(o):
    try:
        import numpy as np
        import pandas as pd
        if isinstance(o, (np.integer,)):
            return int(o)
        if isinstance(o, (np.floating,)):
            return float(o)
        if isinstance(o, pd.Timestamp):
            return o.isoformat()
    except ImportError:
        pass
    if hasattr(o, "isoformat"):
        return o.isoformat()
    return str(o)


def load_json(path, default=None):
    path = Path(path)
    if not path.exists():
        return {} if default is None else default
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json_atomic(path, data, backup=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if backup and path.exists():
        shutil.copy2(path, path.with_suffix(path.suffix + ".bak"))
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, default=_default)
        os.replace(tmp, path)
    except Exception:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


class StateManager:
    """Same interface as TradePilot's StateManager, atomic underneath."""

    def load_state(self, file_path):
        return load_json(file_path, {})

    def load_close_position(self, file_path):
        return load_json(file_path, [])

    def save_state(self, file_path, state):
        save_json_atomic(file_path, state)

    def load_config(self, file_path):
        return load_json(file_path)
