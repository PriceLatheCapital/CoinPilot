"""Per-symbol market context: closed 1m bars plus the closed 5m / 15m bars
(with EMAs and session label) built from them.

Higher timeframes are ALWAYS built from 1-minute bars with the existing
CandlePipeline._closed_resample (complete buckets only, start-labelled, UTC),
the same way in backtest and live. Never fetch 5m/15m candles from Delta
directly -- that would mix sources between backtest and live.

Two ways to fill it, same result (checked by live_engine/tests/test_context_parity.py):
  precompute(one_minute_df)  -- backtest / replay: build all frames once, then
                                advance(t) only reveals bars that were closed at t
  append_minute(...)         -- live: add one closed 1m bar; derived frames are
                                rebuilt when a 5m bucket closes
EMAs are recursive (adjust=False), so a value at bar i is identical whether
computed on the prefix or the full series, as long as the 1m history starts
at the same time.
"""

import pandas as pd

from shared.data_fetcher.candle_pipeline import CandlePipeline
from shared.indicators.ema import add_emas
from shared.indicators.sessions import add_session_column

ONE_MIN = pd.Timedelta(minutes=1)
TIMEFRAMES = {"5m": "5min", "15m": "15min"}


def build_frames(one_minute, safe_end):
    """Closed 5m/15m frames with EMAs (+ session on 15m), exactly as the old live bot built them."""
    out = {}
    for tf, rule in TIMEFRAMES.items():
        bars = CandlePipeline._closed_resample(one_minute, rule, safe_end)
        if bars.empty:
            out[tf] = bars
            continue
        bars = add_emas(bars)
        if tf == "15m":
            bars = add_session_column(bars)
        out[tf] = bars
    return out


class SymbolContextManager:
    def __init__(self, symbol):
        self.symbol = symbol
        self.one_minute = pd.DataFrame()
        self._full = None            # precomputed frames (backtest/replay)
        self._frames = {"5m": pd.DataFrame(), "15m": pd.DataFrame()}
        self.now = None              # start time of the last CLOSED 1m bar

    # ---- backtest / replay ----
    def precompute(self, one_minute):
        self.one_minute = one_minute.sort_index()
        end = self.one_minute.index.max() + ONE_MIN if not self.one_minute.empty else None
        self._full = build_frames(self.one_minute, end) if end is not None else {k: pd.DataFrame() for k in TIMEFRAMES}

    # ---- live ----
    def set_history(self, one_minute):
        self._full = None
        self.one_minute = one_minute.sort_index()
        if not self.one_minute.empty:
            self.now = self.one_minute.index.max()
            self._frames = build_frames(self.one_minute, self.now + ONE_MIN)

    def append_minute(self, ts, row):
        ts = pd.Timestamp(ts)
        if not self.one_minute.empty and ts <= self.one_minute.index.max():
            return
        new = pd.DataFrame([row], index=pd.DatetimeIndex([ts], tz="UTC"))
        self.one_minute = new if self.one_minute.empty else pd.concat([self.one_minute, new])
        self.now = ts
        if (ts + ONE_MIN).minute % 5 == 0:
            self._frames = build_frames(self.one_minute, ts + ONE_MIN)

    # ---- views (only bars closed by `now`) ----
    def advance(self, ts):
        self.now = pd.Timestamp(ts)

    def minute_bar(self, ts=None):
        ts = self.now if ts is None else ts
        return self.one_minute.loc[ts]

    def frame(self, tf, upto=None):
        """Closed bars of timeframe tf whose END is <= the close of minute `upto` (default now)."""
        upto = self.now if upto is None else pd.Timestamp(upto)
        if tf == "1m":
            return self.one_minute.loc[:upto]
        src = self._full[tf] if self._full is not None else self._frames[tf]
        if src.empty:
            return src
        dur = pd.Timedelta(TIMEFRAMES[tf])
        end = src.index.searchsorted(upto + ONE_MIN - dur, side="right")
        return src.iloc[:end]

    def closes_bar(self, tf, ts=None):
        """True if minute ts is the last minute of a tf bucket."""
        ts = self.now if ts is None else pd.Timestamp(ts)
        n = int(pd.Timedelta(TIMEFRAMES[tf]) / ONE_MIN)
        return ((ts + ONE_MIN) - ts.normalize()) % pd.Timedelta(minutes=n) == pd.Timedelta(0)

    def last_bar(self, tf, upto=None):
        f = self.frame(tf, upto)
        return None if f.empty else f.iloc[-1]
