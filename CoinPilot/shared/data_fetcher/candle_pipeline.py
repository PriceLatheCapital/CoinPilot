from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from shared.data_fetcher.delta_history import DeltaHistoryClient
from shared.data_fetcher.parquet_store import ParquetStore


@dataclass(frozen=True)
class PipelineResult:
    fetched_1m_rows: int
    total_1m_rows: int
    total_5m_rows: int
    total_15m_rows: int
    latest_1m: str | None
    latest_5m: str | None
    latest_15m: str | None
    missing_1m_count: int
    missing_1m_examples: list[str]


class CandlePipeline:
    def __init__(
        self,
        symbol: str,
        one_minute_path: Path,
        five_minute_path: Path,
        fifteen_minute_path: Path,
        bootstrap_days: int,
        overlap_minutes: int,
        api_lag_seconds: int,
        max_gap_reports: int,
    ):
        self.symbol = symbol
        self.one_minute_path = one_minute_path
        self.five_minute_path = five_minute_path
        self.fifteen_minute_path = fifteen_minute_path
        self.bootstrap_days = bootstrap_days
        self.overlap_minutes = overlap_minutes
        self.api_lag_seconds = api_lag_seconds
        self.max_gap_reports = max_gap_reports
        self.client = DeltaHistoryClient()

    def _safe_end(self) -> datetime:
        value = datetime.now(timezone.utc) - timedelta(
            seconds=self.api_lag_seconds
        )
        return value.replace(second=0, microsecond=0)

    def _start(self, existing: pd.DataFrame, end: datetime) -> datetime:
        if existing.empty:
            return end - timedelta(days=self.bootstrap_days)
        return (
            existing.index.max().to_pydatetime()
            - timedelta(minutes=self.overlap_minutes)
        )

    @staticmethod
    def _closed_resample(
        one_minute: pd.DataFrame,
        rule: str,
        safe_end: datetime,
    ) -> pd.DataFrame:
        # A bar is valid only when its ending timestamp is <= safe_end.
        if one_minute.empty:
            return pd.DataFrame()

        aggregations = {
            "open": "first",
            "high": "max",
            "low": "min",
            "close": "last",
        }
        if "volume" in one_minute.columns:
            aggregations["volume"] = "sum"
        if "trades" in one_minute.columns:
            aggregations["trades"] = "sum"

        bars = (
            one_minute.sort_index()
            .resample(
                rule,
                label="left",
                closed="left",
                origin="start_day",
            )
            .agg(aggregations)
            .dropna(subset=["open", "high", "low", "close"])
        )

        duration = pd.Timedelta(rule)
        bars = bars.loc[
            bars.index + duration <= pd.Timestamp(safe_end)
        ]

        expected = int(duration / pd.Timedelta(minutes=1))
        counts = (
            one_minute["close"]
            .resample(
                rule,
                label="left",
                closed="left",
                origin="start_day",
            )
            .count()
            .reindex(bars.index)
            .fillna(0)
        )
        return bars.loc[counts == expected].sort_index()

    def _gaps(self, one_minute: pd.DataFrame) -> tuple[int, list[str]]:
        if len(one_minute) < 2:
            return 0, []
        expected = pd.date_range(
            one_minute.index.min(),
            one_minute.index.max(),
            freq="1min",
            tz="UTC",
        )
        missing = expected.difference(one_minute.index)
        examples = [
            value.isoformat()
            for value in missing[: self.max_gap_reports]
        ]
        return len(missing), examples

    def update(self):
        safe_end = self._safe_end()
        old = ParquetStore.load(self.one_minute_path)
        fetched = self.client.fetch_range(
            self.symbol,
            self._start(old, safe_end),
            safe_end,
        )
        one = ParquetStore.append(self.one_minute_path, fetched)
        five = self._closed_resample(one, "5min", safe_end)
        fifteen = self._closed_resample(one, "15min", safe_end)

        ParquetStore.save(self.five_minute_path, five)
        ParquetStore.save(self.fifteen_minute_path, fifteen)

        gap_count, examples = self._gaps(one)
        result = PipelineResult(
            fetched_1m_rows=len(fetched),
            total_1m_rows=len(one),
            total_5m_rows=len(five),
            total_15m_rows=len(fifteen),
            latest_1m=one.index.max().isoformat() if not one.empty else None,
            latest_5m=five.index.max().isoformat() if not five.empty else None,
            latest_15m=fifteen.index.max().isoformat() if not fifteen.empty else None,
            missing_1m_count=gap_count,
            missing_1m_examples=examples,
        )
        return result, one, five, fifteen
