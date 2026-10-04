from datetime import datetime, timezone
import pandas as pd

from shared.data_fetcher.candle_pipeline import CandlePipeline


def frame(periods: int) -> pd.DataFrame:
    index = pd.date_range(
        "2026-01-01 10:00:00",
        periods=periods,
        freq="1min",
        tz="UTC",
    )
    return pd.DataFrame(
        {
            "open": range(periods),
            "high": range(1, periods + 1),
            "low": range(periods),
            "close": range(1, periods + 1),
        },
        index=index,
    )


def test_only_closed_5m_bar_is_returned():
    data = frame(7)
    safe_end = datetime(2026, 1, 1, 10, 7, tzinfo=timezone.utc)
    bars = CandlePipeline._closed_resample(data, "5min", safe_end)
    assert list(bars.index) == [
        pd.Timestamp("2026-01-01 10:00:00", tz="UTC")
    ]


def test_only_closed_15m_bar_is_returned():
    data = frame(17)
    safe_end = datetime(2026, 1, 1, 10, 17, tzinfo=timezone.utc)
    bars = CandlePipeline._closed_resample(data, "15min", safe_end)
    assert list(bars.index) == [
        pd.Timestamp("2026-01-01 10:00:00", tz="UTC")
    ]


def test_missing_minute_rejects_bucket():
    data = frame(5).drop(
        pd.Timestamp("2026-01-01 10:03:00", tz="UTC")
    )
    safe_end = datetime(2026, 1, 1, 10, 5, tzinfo=timezone.utc)
    bars = CandlePipeline._closed_resample(data, "5min", safe_end)
    assert bars.empty
