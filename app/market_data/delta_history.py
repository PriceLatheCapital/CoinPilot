import time
from dataclasses import dataclass
from datetime import datetime, timezone

import pandas as pd
import requests


@dataclass(frozen=True)
class DeltaAPIConfig:
    base_url: str = "https://api.india.delta.exchange/v2/history/candles"
    max_candles_per_call: int = 2000
    timeout_seconds: int = 30
    max_retries: int = 5
    pause_seconds: float = 0.25


class DeltaHistoryClient:
    def __init__(self, config: DeltaAPIConfig = DeltaAPIConfig()):
        self.config = config
        self.session = requests.Session()
        self.session.headers.update({"Accept": "application/json"})

    @staticmethod
    def _unix(value: datetime) -> int:
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return int(value.astimezone(timezone.utc).timestamp())

    def _fetch_window(
        self,
        symbol: str,
        start: datetime,
        end: datetime,
    ) -> pd.DataFrame:
        params = {
            "resolution": "1m",
            "symbol": symbol,
            "start": str(self._unix(start)),
            "end": str(self._unix(end)),
        }
        last_error = None

        for attempt in range(1, self.config.max_retries + 1):
            try:
                response = self.session.get(
                    self.config.base_url,
                    params=params,
                    timeout=self.config.timeout_seconds,
                )
                response.raise_for_status()
                rows = response.json().get("result") or []
                if not rows:
                    return pd.DataFrame()

                df = pd.DataFrame(rows)
                df["time"] = pd.to_datetime(df["time"], unit="s", utc=True)
                columns = [
                    c for c in
                    ["time", "open", "high", "low", "close", "volume", "trades"]
                    if c in df.columns
                ]
                df = df[columns].copy()
                for column in columns:
                    if column != "time":
                        df[column] = pd.to_numeric(df[column], errors="coerce")
                df = df.dropna(subset=["time", "open", "high", "low", "close"])
                return (
                    df.set_index("time")
                    .sort_index()
                    .loc[lambda x: ~x.index.duplicated(keep="last")]
                )
            except Exception as exc:
                last_error = exc
                time.sleep(min(2.0, attempt * 0.3))

        raise RuntimeError(f"Delta candle request failed: {last_error}")

    def fetch_range(
        self,
        symbol: str,
        start: datetime,
        end: datetime,
    ) -> pd.DataFrame:
        if start >= end:
            return pd.DataFrame()

        window = pd.Timedelta(minutes=self.config.max_candles_per_call)
        parts = []
        cursor = start

        while cursor < end:
            cursor_end = min(cursor + window, end)
            part = self._fetch_window(symbol, cursor, cursor_end)
            if not part.empty:
                parts.append(part)
            cursor = cursor_end + pd.Timedelta(minutes=1)
            time.sleep(self.config.pause_seconds)

        if not parts:
            return pd.DataFrame()

        result = pd.concat(parts)
        return result[~result.index.duplicated(keep="last")].sort_index()
