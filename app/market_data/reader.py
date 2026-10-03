from pathlib import Path
import pandas as pd


class Futures1MReader:
    def __init__(self, base_dir: str | Path):
        self.base_dir = Path(base_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def load(self, symbol: str) -> pd.DataFrame:
        path = self.base_dir / f"{symbol}.parquet"
        if not path.exists():
            raise FileNotFoundError(
                f"Parquet not found: {path}. Add the initial candle file first."
            )

        df = pd.read_parquet(path)
        df.index = pd.to_datetime(df.index, utc=True)
        df = df.sort_index()

        required = {"open", "high", "low", "close"}
        missing = required.difference(df.columns)
        if missing:
            raise KeyError(f"Missing required columns: {sorted(missing)}")
        return df

    @staticmethod
    def resample_ohlcv(
        minute_df: pd.DataFrame,
        timeframe: str = "15min",
    ) -> pd.DataFrame:
        if not isinstance(minute_df.index, pd.DatetimeIndex):
            raise TypeError("minute_df index must be a DatetimeIndex")

        aggregations = {
            "open": "first",
            "high": "max",
            "low": "min",
            "close": "last",
        }
        if "volume" in minute_df.columns:
            aggregations["volume"] = "sum"
        if "trades" in minute_df.columns:
            aggregations["trades"] = "sum"

        return (
            minute_df.sort_index()
            .resample(
                timeframe,
                label="left",
                closed="left",
                origin="end_day",
            )
            .agg(aggregations)
            .dropna(subset=["open"])
            .sort_index()
        )
