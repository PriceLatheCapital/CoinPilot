from pathlib import Path
import pandas as pd


class ParquetStore:
    @staticmethod
    def load(path: Path) -> pd.DataFrame:
        if not path.exists():
            return pd.DataFrame()
        df = pd.read_parquet(path)
        df.index = pd.to_datetime(df.index, utc=True)
        return df.sort_index()

    @staticmethod
    def save(path: Path, df: pd.DataFrame) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        result = df.copy()
        result.index = pd.to_datetime(result.index, utc=True)
        result = result[~result.index.duplicated(keep="last")].sort_index()
        missing = {"open", "high", "low", "close"} - set(result.columns)
        if missing:
            raise ValueError(f"Missing OHLC columns: {sorted(missing)}")
        temporary = path.with_suffix(path.suffix + ".tmp")
        result.to_parquet(temporary)
        temporary.replace(path)

    @staticmethod
    def append(path: Path, new_rows: pd.DataFrame) -> pd.DataFrame:
        old = ParquetStore.load(path)
        combined = new_rows if old.empty else pd.concat([old, new_rows])
        combined = combined[~combined.index.duplicated(keep="last")].sort_index()
        ParquetStore.save(path, combined)
        return combined
