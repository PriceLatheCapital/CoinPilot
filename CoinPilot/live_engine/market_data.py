"""Live market data: a thin wrapper around the EXISTING Delta candle code
(shared/data_fetcher/candle_pipeline.py + delta_history.py, unchanged).

How the existing code labels and closes bars (see README in this folder):
  - Delta /v2/history/candles, resolution 1m, epoch seconds -> UTC index,
    each bar labelled by its START time.
  - Every poll re-fetches from (last stored bar - 3 min) up to
    now - api_lag (floored to the minute) and overwrites overlaps, so a
    candle stored while still forming is corrected on the next poll.
  - Because that fetch can include the still-forming minute, this wrapper
    only hands a 1m bar to strategies once bar_start + 1 min <= safe_end.
  - 5m/15m bars are built from 1m bars, complete buckets only.
"""

import datetime as dt
import logging
import time

import pandas as pd
import requests

from shared.data_fetcher.history_loader import make_pipeline

log = logging.getLogger("live.data")
ONE_MIN = pd.Timedelta(minutes=1)
PUBLIC_URL = "https://api.india.delta.exchange"


class BarStore:
    """Closed 1m bars per symbol, UTC start-labelled (spec contract)."""

    def __init__(self):
        self._frames = {}

    def set_history(self, symbol, df):
        self._frames[symbol] = df.sort_index()

    def add_bar(self, symbol, ts, o, h, l, c, v):
        row = pd.DataFrame([{"open": o, "high": h, "low": l, "close": c, "volume": v}],
                           index=pd.DatetimeIndex([pd.Timestamp(ts)]))
        f = self._frames.get(symbol)
        self._frames[symbol] = row if f is None or f.empty else pd.concat([f[f.index != row.index[0]], row]).sort_index()

    def frame(self, symbol, upto=None):
        f = self._frames.get(symbol, pd.DataFrame())
        return f if upto is None else f.loc[:upto]

    def has_bar(self, symbol, ts):
        return pd.Timestamp(ts) in self._frames.get(symbol, pd.DataFrame()).index

    def last_bar_time(self, symbol):
        f = self._frames.get(symbol)
        return None if f is None or f.empty else f.index.max()


class DeltaCandleFeed:
    """REST polling feed built on the existing CandlePipeline. Same interface
    as the spec's Feed; connect/subscribe are no-ops for REST."""

    def __init__(self, symbols, history_days=60, api_lag_seconds=2, data_dir=None):
        self.symbols = list(symbols)
        self.api_lag = api_lag_seconds
        kw = {"data_dir": data_dir} if data_dir else {}
        self.pipelines = {s: make_pipeline(s, history_days, api_lag_seconds, **kw) for s in self.symbols}
        self.bars = BarStore()
        self.last_emitted = {}
        self.last_update = None
        self.last_result = {}
        self.session = requests.Session()

    def connect(self):
        pass

    def close(self):
        pass

    def reconnect(self):
        self.session = requests.Session()

    def subscribe(self, symbols):
        pass

    def safe_end(self, now=None):
        now = now or dt.datetime.now(dt.timezone.utc)
        return pd.Timestamp((now - dt.timedelta(seconds=self.api_lag)).replace(second=0, microsecond=0))

    def fetch_history(self, symbol, start=None, end=None):
        """Bring the parquet up to date (existing pipeline) and return CLOSED 1m bars."""
        result, one, _, _ = self.pipelines[symbol].update()
        self.last_result[symbol] = result
        self.last_update = time.time()
        closed = one.loc[: self.safe_end() - ONE_MIN]
        self.bars.set_history(symbol, closed)
        self.last_emitted[symbol] = closed.index.max() if not closed.empty else None
        return closed

    def finalize_upto(self, minute=None):
        """Poll Delta; return {symbol: DataFrame of newly CLOSED 1m bars}, oldest first.
        Gaps are refetched automatically by the pipeline's overlap window."""
        out = {}
        limit = (pd.Timestamp(minute) if minute is not None else self.safe_end() - ONE_MIN)
        for s in self.symbols:
            result, one, _, _ = self.pipelines[s].update()
            self.last_result[s] = result
            self.last_update = time.time()
            last = self.last_emitted.get(s)
            new = one.loc[:limit]
            if last is not None:
                new = new.loc[new.index > last]
            if not new.empty:
                for ts, r in new.iterrows():
                    self.bars.add_bar(s, ts, r["open"], r["high"], r["low"], r["close"], r.get("volume", 0))
                self.last_emitted[s] = new.index.max()
            out[s] = new
        return out

    def seconds_since_update(self):
        return float("inf") if self.last_update is None else time.time() - self.last_update

    def ltp(self, symbol):
        try:
            r = self.session.get(f"{PUBLIC_URL}/v2/tickers/{symbol}", timeout=5)
            res = r.json().get("result") or {}
            v = res.get("close") or res.get("mark_price")
            return float(v) if v is not None else None
        except Exception as e:
            log.debug("ltp %s failed: %s", symbol, e)
            return None


class ReplayFeed:
    """Tests / --replay: serves stored 1m history bar by bar with the same interface."""

    def __init__(self, frames, start):
        self.frames = {s: f.sort_index() for s, f in frames.items()}
        self.start = pd.Timestamp(start)
        self.symbols = list(frames)
        self.bars = BarStore()

    def fetch_history(self, symbol, start=None, end=None):
        f = self.frames[symbol].loc[: self.start - ONE_MIN]
        self.bars.set_history(symbol, f)
        return f

    def minutes(self, symbol, end=None):
        f = self.frames[symbol].loc[self.start:]
        return f if end is None else f.loc[:end]

    def seconds_since_update(self):
        return 0.0

    def ltp(self, symbol):
        return None
