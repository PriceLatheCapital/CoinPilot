import pandas as pd

from app.strategy.levels import add_daily_levels


def test_r1_to_r5_are_created():
    index = pd.date_range(
        "2026-01-01",
        periods=4,
        freq="12h",
        tz="UTC",
    )
    df = pd.DataFrame(
        {
            "open": [100, 101, 102, 103],
            "high": [110, 111, 112, 113],
            "low": [90, 91, 92, 93],
            "close": [105, 106, 107, 108],
        },
        index=index,
    )
    result = add_daily_levels(
        df,
        lookback=2,
        min_history=1,
    )
    for level in ("R1", "R2", "R3", "R4", "R5"):
        assert f"{level}_up" in result.columns
        assert f"{level}_down" in result.columns
