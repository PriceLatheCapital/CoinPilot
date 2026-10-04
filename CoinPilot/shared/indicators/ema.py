import pandas as pd


def ema(series: pd.Series, length: int) -> pd.Series:
    return series.ewm(span=length, adjust=False, min_periods=length).mean()


def add_emas(df: pd.DataFrame) -> pd.DataFrame:
    result = df.copy()
    for length in (9, 20, 50, 200):
        result[f"EMA{length}"] = ema(result["close"], length)
    return result
