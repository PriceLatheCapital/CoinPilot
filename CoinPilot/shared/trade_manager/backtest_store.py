"""Saved backtest runs, read by the dashboard's Backtest views.

    strategies_data/backtests/<account>/<strategy>/<YYYYMMDD_YYYYMMDD>.parquet   one row per fill
    strategies_data/backtests/<account>/<strategy>/<YYYYMMDD_YYYYMMDD>.json      run meta

Fills are stored in the SAME shape as the live store's `trades` table (ts,
trade_date, account, mode='backtest', strategy_id, side, intent, size,
contract_value, price, fees, funding, ...), so the dashboard pairs and scores
backtest and live trades with the exact same code. The meta carries the
capital figures the run used (total capital, allocated capital) and the risk +
strategy settings. The period in the file name is derived from the data.
Saving the same account/strategy/period again replaces that run.
"""

import datetime as dt
import json
import os
from pathlib import Path

import pandas as pd

from config_files.project_config import STRATEGIES_DATA_DIR
from shared.utils.state_manager import save_json_atomic

FILL_COLS = ["ts", "trade_date", "account", "mode", "strategy_id", "symbol", "contract", "side", "intent", "size",
             "contract_value", "price", "intended_price", "leverage", "fees", "funding", "sl", "tp", "reason",
             "entry_number", "status"]


def backtests_dir():
    return Path(os.environ.get("COINPILOT_BACKTESTS_DIR", STRATEGIES_DATA_DIR / "backtests"))


def _trading_day(ts, reset_utc):
    hh, mm = map(int, reset_utc.split(":"))
    return (ts - pd.Timedelta(hours=hh, minutes=mm)).dt.date.astype(str)


def to_fills(trades, account, contract_value_fn, reset_utc="00:00"):
    """run_backtest()['trades'] (TradeRecord rows) -> store-shaped fills."""
    t = trades[trades["status"] == "filled"].copy()
    if t.empty:
        return pd.DataFrame(columns=FILL_COLS)
    ts = pd.to_datetime(t["time"])
    ts = ts.dt.tz_localize("UTC") if ts.dt.tz is None else ts.dt.tz_convert("UTC")
    t["ts"] = ts.map(lambda x: x.isoformat())
    t["trade_date"] = _trading_day(ts, reset_utc)
    t["account"] = account
    t["mode"] = "backtest"
    t["contract"] = t["contract"].fillna(t["symbol"]) if "contract" in t else t["symbol"]
    t["contract_value"] = t["symbol"].map(contract_value_fn)
    t["intended_price"] = t["price"]
    for c in FILL_COLS:
        if c not in t:
            t[c] = None
    return t[FILL_COLS].reset_index(drop=True)


def _round_trips(fills):
    """Closed trades = closes that bring the position back to flat (a partial close is not a trade)."""
    n = 0
    for _, f in fills.groupby("contract"):
        pos = (f["size"].astype(float) * f["side"].map({"BUY": 1, "SELL": -1})).cumsum()
        n += int(((f["intent"] == "close") & (pos.abs() < 1e-9)).sum())
    return n


class BacktestRunStore:
    def __init__(self, root=None):
        self.root = Path(root) if root else backtests_dir()

    # ---------------------------------------------------------------- write
    def save(self, account, fills, total_capital, allocated_capital=None, settings=None, label=None):
        """fills: store-shaped (see to_fills). One run file per strategy. Returns the meta dicts written."""
        out = []
        if fills is None or fills.empty:
            return out
        for sid, g in fills.groupby("strategy_id"):
            days = sorted(g["trade_date"].astype(str))
            period = f"{days[0].replace('-', '')}_{days[-1].replace('-', '')}"
            folder = self.root / account / str(sid)
            folder.mkdir(parents=True, exist_ok=True)
            g = g.reset_index(drop=True)
            g.insert(0, "id", range(1, len(g) + 1))
            tmp = folder / f".{period}.parquet.tmp"
            g.to_parquet(tmp, index=False)
            os.replace(tmp, folder / f"{period}.parquet")
            closes = _round_trips(g)
            meta = {
                "account": account, "strategy": str(sid), "run_period": period, "start": days[0], "end": days[-1],
                "fills": int(len(g)), "trades": closes, "total_capital": float(total_capital),
                "allocated_capital": (allocated_capital or {}).get(sid) if isinstance(allocated_capital, dict)
                else allocated_capital,
                "label": label, "settings": (settings or {}).get(sid, settings) if isinstance(settings, dict) else None,
                "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                "file": f"{account}/{sid}/{period}.parquet",
            }
            save_json_atomic(folder / f"{period}.json", meta)
            out.append(meta)
        return out

    # ---------------------------------------------------------------- read
    def runs(self, account=None):
        """Every saved run's meta, newest first."""
        if not self.root.exists():
            return []
        metas = []
        pattern = f"{account}/*/*.json" if account else "*/*/*.json"
        for p in self.root.glob(pattern):
            try:
                metas.append(json.loads(p.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
        return sorted(metas, key=lambda m: m.get("generated_at") or "", reverse=True)

    def latest_runs(self, account=None):
        """The most recently saved run per (account, strategy) -- what the dashboard shows,
        so overlapping runs of one strategy are never double counted."""
        seen, out = set(), []
        for m in self.runs(account):
            key = (m["account"], m["strategy"])
            if key not in seen:
                seen.add(key)
                out.append(m)
        return out

    def accounts(self):
        return sorted({m["account"] for m in self.runs()})

    def strategies(self, account):
        return sorted({m["strategy"] for m in self.runs(account)})

    def fills(self, account, strategy=None):
        """Store-shaped fills of the latest run per strategy (+ that run's capital figures)."""
        frames = []
        for m in self.latest_runs(account):
            if strategy and strategy != "all" and m["strategy"] != strategy:
                continue
            p = self.root / m["file"]
            if not p.exists():
                continue
            df = pd.read_parquet(p)
            df["total_capital"] = m.get("total_capital")
            df["allocated_capital"] = m.get("allocated_capital")
            frames.append(df)
        if not frames:
            return pd.DataFrame(columns=["id"] + FILL_COLS)
        df = pd.concat(frames, ignore_index=True).sort_values(["ts", "id"]).reset_index(drop=True)
        df["id"] = range(1, len(df) + 1)
        return df
