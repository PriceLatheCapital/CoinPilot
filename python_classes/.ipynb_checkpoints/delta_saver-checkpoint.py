import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import pandas as pd
import requests


# ---------------------------
# Delta Exchange -> Parquet updater (UTC, dedup, append)
# ---------------------------

@dataclass
class DeltaAPIConfig:
    base_url: str = "https://api.india.delta.exchange/v2/history/candles"
    max_candles_per_call: int = 2000
    sleep_s: float = 0.35          # be gentle with rate limits
    timeout_s: int = 30
    max_retries: int = 5


_RES_SECONDS = {
    "1m": 60,
    "5m": 5 * 60,
    "15m": 15 * 60,
    "30m": 30 * 60,
    "1h": 60 * 60,
    "4h": 4 * 60 * 60,
    "1d": 24 * 60 * 60,
}


def _to_unix_seconds_utc(dt_like: datetime) -> int:
    """Datetime -> unix seconds (UTC)."""
    if dt_like.tzinfo is None:
        dt_like = dt_like.replace(tzinfo=timezone.utc)
    else:
        dt_like = dt_like.astimezone(timezone.utc)
    return int(dt_like.timestamp())


def _utc_now_floor_minute() -> datetime:
    now = datetime.now(timezone.utc)
    return now.replace(second=0, microsecond=0)


class DeltaCandleParquetUpdater:
    """
    Updates your {symbol}.parquet file (UTC index) by fetching new candles from Delta Exchange.
    - Always fetch from the last timestamp present in the parquet (NOT last+1). (Safer)
    - Concat + drop duplicates on index
    - Stores in UTC "as it is"
    """

    def __init__(self, base_dir: str | Path, api_cfg: DeltaAPIConfig = DeltaAPIConfig()):
        self.base_dir = Path(base_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.api_cfg = api_cfg
        self.session = requests.Session()
        self.session.headers.update({"Accept": "application/json"})

    def _fetch_window(self, symbol: str, resolution: str, start_ts: int, end_ts: int) -> pd.DataFrame:
        """Fetch one window. Returns df with UTC DatetimeIndex named 'time'."""
        params = {
            "resolution": resolution,
            "symbol": symbol,
            "start": str(start_ts),
            "end": str(end_ts),
        }

        last_err = None
        for attempt in range(1, self.api_cfg.max_retries + 1):
            try:
                resp = self.session.get(self.api_cfg.base_url, params=params, timeout=self.api_cfg.timeout_s)
                resp.raise_for_status()
                payload = resp.json()

                rows = payload.get("result") or []
                if not rows:
                    return pd.DataFrame()

                df = pd.DataFrame(rows)

                # Delta returns "time" in unix seconds; store as UTC
                df["time"] = pd.to_datetime(df["time"], unit="s", utc=True)

                # Standardize columns (Delta commonly returns: time, open, high, low, close, volume)
                keep = [c for c in ["time", "open", "high", "low", "close", "volume", "trades"] if c in df.columns]
                df = df[keep].copy()

                # Ensure numeric for OHLCV if present
                for c in ["open", "high", "low", "close", "volume", "trades"]:
                    if c in df.columns:
                        df[c] = pd.to_numeric(df[c], errors="coerce")

                df = df.dropna(subset=["time"]).sort_values("time")
                df = df.set_index("time")
                df.index.name = "time"
                return df

            except Exception as e:
                last_err = e
                # simple backoff
                time.sleep(min(2.0, 0.25 * attempt))

        raise RuntimeError(f"Delta fetch failed after retries. Last error: {last_err}")

    def fetch_all(self, symbol: str, resolution: str, start_dt_utc: datetime, end_dt_utc: datetime) -> pd.DataFrame:
        """Fetch full range by chunking using max_candles_per_call."""
        if resolution not in _RES_SECONDS:
            raise ValueError(f"Unsupported resolution: {resolution}. Supported: {list(_RES_SECONDS)}")

        start_ts = _to_unix_seconds_utc(start_dt_utc)
        end_ts = _to_unix_seconds_utc(end_dt_utc)

        if start_ts >= end_ts:
            return pd.DataFrame()

        step = _RES_SECONDS[resolution]
        window = self.api_cfg.max_candles_per_call * step

        out_parts: list[pd.DataFrame] = []
        cur = start_ts

        while cur < end_ts:
            cur_end = min(cur + window, end_ts)
            df_chunk = self._fetch_window(symbol, resolution, cur, cur_end)
            if not df_chunk.empty:
                out_parts.append(df_chunk)

            cur = cur_end + step  # move forward by 1 candle step
            time.sleep(self.api_cfg.sleep_s)

        if not out_parts:
            return pd.DataFrame()

        df = pd.concat(out_parts, axis=0)
        df = df[~df.index.duplicated(keep="last")]
        df = df.sort_index()
        return df

    def update_parquet(
        self,
        symbol: str,
        resolution: str = "1m",
        end_dt_utc: Optional[datetime] = None,
        lag_minutes: int = 2,
    ) -> dict:
        """
        Update {symbol}.parquet inside base_dir.

        Rules you asked:
        - If last timestamp in parquet is e.g. 2025-12-08, we fetch starting FROM that timestamp (not last+1).
        - Dedup by time, keep last
        - Keep UTC index

        end_dt_utc:
            If None, uses now- lag_minutes (UTC) to avoid partially formed latest candles.
        """
        path = self.base_dir / f"{symbol}.parquet"

        if end_dt_utc is None:
            end_dt_utc = _utc_now_floor_minute() - timedelta(minutes=lag_minutes)

        # Load existing parquet if present
        if path.exists():
            df_old = pd.read_parquet(path)
            if not isinstance(df_old.index, pd.DatetimeIndex):
                raise TypeError(f"{path} index is not DatetimeIndex. Fix your stored parquet first.")

            # force UTC on index (without changing instants)
            if df_old.index.tz is None:
                df_old.index = df_old.index.tz_localize("UTC")
            else:
                df_old.index = df_old.index.tz_convert("UTC")

            df_old = df_old.sort_index()
            last_ts = df_old.index.max()

            # IMPORTANT: fetch FROM last_ts (not last_ts + 1 candle)
            start_dt_utc = last_ts.to_pydatetime()
            if start_dt_utc.tzinfo is None:
                start_dt_utc = start_dt_utc.replace(tzinfo=timezone.utc)
            else:
                start_dt_utc = start_dt_utc.astimezone(timezone.utc)

        else:
            df_old = None
            # If new file, you must decide a start date
            raise FileNotFoundError(
                f"{path} not found. Create it first with an initial download, then run update.\n"
                f"(If you want, I can also add an init_parquet(symbol, start_dt, end_dt) helper.)"
            )

        df_new = self.fetch_all(symbol, resolution, start_dt_utc, end_dt_utc)

        if df_new.empty:
            return {
                "symbol": symbol,
                "path": str(path),
                "added_rows": 0,
                "old_rows": int(len(df_old)) if df_old is not None else 0,
                "new_rows_fetched": 0,
                "final_rows": int(len(df_old)) if df_old is not None else 0,
                "start_fetch": str(start_dt_utc),
                "end_fetch": str(end_dt_utc),
                "status": "no_new_data",
            }

        # Combine + de-duplicate by timestamp
        df_combined = pd.concat([df_old, df_new], axis=0)
        df_combined = df_combined[~df_combined.index.duplicated(keep="last")]
        df_combined = df_combined.sort_index()

        # Save back (UTC index preserved)
        df_combined.to_parquet(path)

        return {
            "symbol": symbol,
            "path": str(path),
            "added_rows": int(len(df_combined) - len(df_old)),
            "old_rows": int(len(df_old)),
            "new_rows_fetched": int(len(df_new)),
            "final_rows": int(len(df_combined)),
            "start_fetch": str(start_dt_utc),
            "end_fetch": str(end_dt_utc),
            "status": "updated",
        }