"""SQLite live store (live_data/live.db): the engine writes, the dashboard reads
and queues commands. WAL mode, short per-call connections, safe from any thread.

  trades    every fill (signal / paper / live), same fields as TradeRecord
  events    what happened and why
  commands  dashboard -> engine requests
  kv        status / heartbeat / positions snapshots
"""

import datetime as dt
import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

import pandas as pd

SCHEMA = """
CREATE TABLE IF NOT EXISTS trades (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL, trade_date TEXT NOT NULL,
  account TEXT NOT NULL, mode TEXT NOT NULL, strategy_id TEXT NOT NULL,
  symbol TEXT, contract TEXT, side TEXT, intent TEXT,
  size REAL, contract_value REAL, price REAL, intended_price REAL,
  leverage REAL, fees REAL, funding REAL,
  sl REAL, tp REAL, reason TEXT, entry_number INTEGER,
  status TEXT, broker_status TEXT, order_ids TEXT, analysis TEXT
);
CREATE INDEX IF NOT EXISTS trades_day ON trades(trade_date);
CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, level TEXT NOT NULL,
  kind TEXT NOT NULL, strategy_id TEXT, message TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS commands (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, type TEXT NOT NULL,
  payload TEXT, status TEXT NOT NULL DEFAULT 'pending', result TEXT, done_ts TEXT);
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT, ts TEXT);
"""

COMMAND_TYPES = {"close_position", "close_strategy", "close_all", "pause_strategy", "resume_strategy",
                 "pause_all", "resume_all"}

TRADE_COLS = ["ts", "trade_date", "account", "mode", "strategy_id", "symbol", "contract", "side", "intent", "size",
              "contract_value", "price", "intended_price", "leverage", "fees", "funding", "sl", "tp", "reason",
              "entry_number", "status", "broker_status", "order_ids", "analysis"]


def now_iso():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def _jsonable(o):
    if isinstance(o, (pd.Timestamp, dt.datetime, dt.date, dt.time)):
        return o.isoformat()
    if hasattr(o, "item"):
        try:
            return o.item()
        except Exception:
            pass
    if hasattr(o, "__dict__"):
        return {k: v for k, v in vars(o).items() if not k.startswith("_")}
    return str(o)


def dumps(o):
    return json.dumps(o, default=_jsonable)


class LiveStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self._conn() as c:
            c.executescript(SCHEMA)

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(str(self.path), timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            yield conn
            conn.commit()
        finally:
            conn.close()

    # ---- trades ----
    def add_trade(self, row):
        vals = [row.get(c) for c in TRADE_COLS]
        vals[TRADE_COLS.index("analysis")] = dumps(row.get("analysis") or {})
        vals[TRADE_COLS.index("order_ids")] = dumps(row.get("order_ids") or [])
        with self._lock, self._conn() as c:
            return c.execute(f"INSERT INTO trades ({','.join(TRADE_COLS)}) VALUES ({','.join('?' * len(TRADE_COLS))})",
                             vals).lastrowid

    def trades(self, trade_date=None, account=None, mode=None, since=None):
        q, args = "SELECT * FROM trades WHERE 1=1", []
        for col, val in (("trade_date", trade_date), ("account", account), ("mode", mode)):
            if val:
                q += f" AND {col} = ?"
                args.append(str(val))
        if since:
            q += " AND ts >= ?"
            args.append(str(since))
        with self._conn() as c:
            return [dict(r) for r in c.execute(q + " ORDER BY id", args)]

    def trades_df(self, **kw):
        df = pd.DataFrame(self.trades(**kw))
        if df.empty:
            return df
        df["analysis"] = df["analysis"].map(lambda s: json.loads(s) if s else {})
        df["time"] = pd.to_datetime(df["ts"], utc=True)
        return df

    def open_positions(self):
        """Net open contracts per (mode, strategy, contract) across ALL recorded fills (24/7 market)."""
        pos = {}
        for t in self.trades():
            if t["status"] != "filled":
                continue
            key = (t["mode"], t["strategy_id"], t["contract"])
            p = pos.setdefault(key, {"mode": t["mode"], "account": t["account"], "strategy": t["strategy_id"],
                                     "contract": t["contract"], "symbol": t["symbol"], "size": 0.0, "avg_price": 0.0,
                                     "contract_value": t["contract_value"], "leverage": t["leverage"],
                                     "sl": None, "tp": None, "opened_at": None, "realised": 0.0})
            q = float(t["size"] or 0) * (1 if t["side"] == "BUY" else -1)
            price = float(t["price"])
            if p["size"] == 0 or (p["size"] > 0) == (q > 0):
                if p["size"] == 0:
                    p.update(opened_at=t["ts"], sl=t["sl"], tp=t["tp"], leverage=t["leverage"])
                new = p["size"] + q
                p["avg_price"] = (p["avg_price"] * abs(p["size"]) + price * abs(q)) / abs(new)
                p["size"] = new
            else:
                close = min(abs(q), abs(p["size"]))
                d = 1 if p["size"] > 0 else -1
                p["realised"] += (price - p["avg_price"]) * close * float(t["contract_value"] or 0) * d
                p["size"] -= d * close
        return [p for p in pos.values() if abs(p["size"]) > 1e-9]

    # ---- events ----
    def add_event(self, level, kind, message, strategy_id=None, data=None, ts=None):
        with self._lock, self._conn() as c:
            c.execute("INSERT INTO events (ts, level, kind, strategy_id, message, data) VALUES (?,?,?,?,?,?)",
                      (ts or now_iso(), level, kind, strategy_id, message, dumps(data) if data is not None else None))

    def events(self, limit=100, since_id=None):
        q, args = "SELECT * FROM events", []
        if since_id:
            q += " WHERE id > ?"
            args.append(since_id)
        with self._conn() as c:
            return [dict(r) for r in c.execute(q + " ORDER BY id DESC LIMIT ?", args + [limit])]

    # ---- commands ----
    def add_command(self, ctype, payload=None):
        if ctype not in COMMAND_TYPES:
            raise ValueError(f"unknown command {ctype}")
        with self._lock, self._conn() as c:
            return c.execute("INSERT INTO commands (ts, type, payload) VALUES (?,?,?)",
                             (now_iso(), ctype, dumps(payload or {}))).lastrowid

    def pending_commands(self):
        with self._conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM commands WHERE status='pending' ORDER BY id")]

    def finish_command(self, cid, ok, result):
        with self._lock, self._conn() as c:
            c.execute("UPDATE commands SET status=?, result=?, done_ts=? WHERE id=?",
                      ("done" if ok else "failed", str(result), now_iso(), cid))

    def commands(self, limit=30):
        with self._conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM commands ORDER BY id DESC LIMIT ?", (limit,))]

    # ---- kv ----
    def put(self, key, value):
        with self._lock, self._conn() as c:
            c.execute("INSERT INTO kv (key, value, ts) VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value, ts=excluded.ts",
                      (key, dumps(value), now_iso()))

    def get(self, key, default=None):
        v = self.get_with_ts(key)
        return default if v is None else v[0]

    def get_with_ts(self, key):
        with self._conn() as c:
            r = c.execute("SELECT value, ts FROM kv WHERE key=?", (key,)).fetchone()
        return None if r is None else (json.loads(r["value"]), r["ts"])
