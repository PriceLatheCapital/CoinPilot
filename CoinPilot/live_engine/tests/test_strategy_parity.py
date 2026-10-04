"""The bar-by-bar EmaSegmentStrategy must find exactly the signals the old
live bot's generate_signals() finds on the same history (incl. gaps).

Run: python -m live_engine.tests.test_strategy_parity     (or pytest)
"""

import pandas as pd

from live_engine.tests.reference.segment_strategy_original import generate_signals
from live_engine.tests.synthetic import synthetic_minutes
from shared.data_fetcher.candle_pipeline import CandlePipeline
from shared.indicators.ema import add_emas
from shared.indicators.levels import add_daily_levels
from shared.indicators.sessions import add_session_column
from shared.runner.strategy_runner import StrategyRunner
from strategies.ema_segment.ema_segment import EmaSegmentStrategy
from strategy_manager.symbol_context_manager import SymbolContextManager

from strategies.ema_segment.ema_segment_config import ema_segment_config_dict

CFG = {"BTCUSD": dict(ema_segment_config_dict["BTCUSD"], min_segment_move_pct=0.5, min_green_candles=5,
                      min_red_candles=5, breakout_buffer=0.0, ema50_tolerance_points=20.0)}


class NullOM:
    def process_order(self, order):
        return {"status": "rejected", "reason": "parity test"}


def old_signals(one):
    safe_end = one.index.max() + pd.Timedelta(minutes=1)
    fifteen = CandlePipeline._closed_resample(one, "15min", safe_end)
    prepared = add_session_column(add_emas(add_daily_levels(fifteen, lookback=60, min_history=10)))
    sigs = generate_signals(prepared, one, **{k: CFG["BTCUSD"][k] for k in (
        "min_segment_move_pct", "min_green_candles", "min_red_candles", "breakout_buffer", "ema50_tolerance_points")})
    return [s.to_dict() | {"signal_id": s.signal_id} for s in sigs]


def new_signals(one, live_mode=False):
    ctx = SymbolContextManager("BTCUSD")
    strat = EmaSegmentStrategy("ema_segment", NullOM(), {"BTCUSD": ctx}, CFG)
    runner = StrategyRunner([strat], {"BTCUSD": ctx})
    if not live_mode:
        ctx.precompute(one)
        runner.run()
    else:
        warm = 3 * 1440
        ctx.set_history(one.iloc[:warm])
        runner.run()                                   # replay warm-up (orders suppressed in live)
        for ts, row in one.iloc[warm:].iterrows():     # then minute by minute like the live feed
            ctx.append_minute(ts, row.to_dict())
            runner.step("BTCUSD", ts)
    return strat.signals


def compare(a, b):
    assert len(a) == len(b), f"signal count differs: old {len(a)} vs new {len(b)}"
    for x, y in zip(a, b):
        for k, v in x.items():
            w = y[k]
            if isinstance(v, float) and isinstance(w, float):
                assert (pd.isna(v) and pd.isna(w)) or abs(v - w) < 1e-9, (k, v, w)
            else:
                assert v == w, (k, v, w)


def test_parity_precomputed():
    one = synthetic_minutes(days=20, gaps=40)
    a, b = old_signals(one), new_signals(one)
    assert len(a) > 3, "synthetic data produced too few signals to be a meaningful test"
    compare(a, b)


def test_parity_live_minute_feed():
    one = synthetic_minutes(days=8, seed=11, gaps=10)
    a, b = old_signals(one), new_signals(one, live_mode=True)
    compare(a, b)


if __name__ == "__main__":
    for t in (test_parity_precomputed, test_parity_live_minute_feed):
        t()
        print("PASS", t.__name__)
