from pathlib import Path
import pandas as pd
import numpy as np
import pandas_ta as ta

class Futures1MReader:
    """
    Reader for 1-minute futures OHLC data stored as Parquet.
    """

    def __init__(self, base_dir: str | Path):
        """
        base_dir example:
        C:\\Users\\Abhishek\\Downloads\\Private\\Crypto\\DataBase\\futures_1m
        """
        self.base_dir = Path(base_dir)

        if not self.base_dir.exists():
            raise FileNotFoundError(f"Base directory not found: {self.base_dir}")

    # -------------------------------------------------
    # Core loader
    # -------------------------------------------------
    def load(
        self,
        symbol: str,
        start: str | None = None,
        end: str | None = None,
        columns: list[str] | None = None,
    ) -> pd.DataFrame:
        """
        Load 1-minute OHLC data for a symbol.

        Parameters
        ----------
        symbol : str
            e.g. "BTCUSD"
        start : str | None
            e.g. "2025-12-01"
        end : str | None
            e.g. "2025-12-15"
        columns : list[str] | None
            e.g. ["open", "high", "low", "close"]

        Returns
        -------
        pd.DataFrame
        """
        path = self.base_dir / f"{symbol}.parquet"

        if not path.exists():
            raise FileNotFoundError(f"Parquet not found for symbol {symbol}: {path}")

        df = pd.read_parquet(path)

        # Ensure datetime index
        df.index = pd.to_datetime(df.index, utc=True)
        df = df.sort_index()

        # Date filtering
        if start or end:
            df = df.loc[start:end]

        # Column filtering
        if columns is not None:
            missing = set(columns) - set(df.columns)
            if missing:
                raise KeyError(f"Missing columns {missing} in {symbol}")
            df = df[columns]

        return df

    # -------------------------------------------------
    # Utility helpers
    # -------------------------------------------------
    def available_symbols(self) -> list[str]:
        """List all symbols available in futures_1m"""
        return sorted(p.stem for p in self.base_dir.glob("*.parquet"))

    def info(self, symbol: str) -> dict:
        """Quick metadata for a symbol"""
        df = self.load(symbol)
        return {
            "symbol": symbol,
            "rows": len(df),
            "start": df.index.min(),
            "end": df.index.max(),
            "columns": list(df.columns),
        }


    def resample_ohlcv(
        self,
        minute_df: pd.DataFrame,
        timeframe: str = "5min",
        label: str = "left",
        closed: str = "left",
        origin: str = "end_day",
        drop_empty: bool = True,
    ) -> pd.DataFrame:
        """
        Resample 1-minute OHLCV -> higher timeframe using stable day-aligned bins.
    
        Expects minute_df index as DatetimeIndex (ideally UTC) and columns:
        open, high, low, close, volume (volume optional).
    
        Parameters
        ----------
        minute_df : pd.DataFrame
        timeframe : str
            e.g. "5min", "15min", "1H", "4H", "1D"
        label, closed : str
            "left"/"right" — candle timestamp and interval closure.
            For start-timestamp candles, use left/left.
        origin : str
            "end_day" recommended for 24x7 crypto to keep bins aligned to day boundary.
        drop_empty : bool
            Drop candles with no trades (open is NaN).
    
        Returns
        -------
        pd.DataFrame
        """
        if not isinstance(minute_df.index, pd.DatetimeIndex):
            raise TypeError("minute_df index must be a pandas DatetimeIndex")
    
        df = minute_df.sort_index()
    
        agg = {}
        for col, how in [
            ("open", "first"),
            ("high", "max"),
            ("low", "min"),
            ("close", "last"),
            ("volume", "sum"),
            ("trades", "sum"),   # if you have it
        ]:
            if col in df.columns:
                agg[col] = how
    
        if not {"open", "high", "low", "close"}.issubset(df.columns):
            missing = {"open", "high", "low", "close"} - set(df.columns)
            raise KeyError(f"Missing required OHLC columns: {missing}")
    
        out = (
            df.resample(timeframe, label=label, closed=closed, origin=origin)
              .agg(agg)
              .sort_index()
        )
    
        if drop_empty:
            out = out.dropna(subset=["open"])
    
        return out