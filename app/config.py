from dataclasses import dataclass
from pathlib import Path
import os
from dotenv import load_dotenv


def _bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    app_name: str
    log_level: str
    symbol: str
    data_dir: Path
    state_file: Path
    diagnostics_file: Path
    log_file: Path
    telegram_bot_token: str
    telegram_chat_id: str
    candle_close_delay_seconds: int
    api_lag_seconds: int
    bootstrap_days: int
    fetch_overlap_minutes: int
    max_gap_reports: int
    level_lookback_days: int
    level_min_history_days: int
    level_range_mode: str
    min_segment_move_pct: float
    min_green_candles: int
    min_red_candles: int
    breakout_buffer: float
    ema50_tolerance_points: float
    order_execution_enabled: bool
    delta_environment: str
    delta_api_key: str
    delta_api_secret: str
    delta_raise_for_status: bool
    risk_pct_per_trade: float
    leverage: int
    reward_risk_ratio: float
    sl_max_risk_pct: float
    sl_ema5_buffer_points: float

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv()
        value = cls(
            app_name=os.getenv("APP_NAME", "Delta Segment Live Bot"),
            log_level=os.getenv("LOG_LEVEL", "INFO"),
            symbol=os.getenv("SYMBOL", "BTCUSD").strip(),
            data_dir=Path(os.getenv("DATA_DIR", "data/market")),
            state_file=Path(os.getenv("STATE_FILE", "data/state.json")),
            diagnostics_file=Path(os.getenv("DIAGNOSTICS_FILE", "data/diagnostics.json")),
            log_file=Path(os.getenv("LOG_FILE", "logs/live_bot.log")),
            telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
            telegram_chat_id=os.getenv("TELEGRAM_CHAT_ID", "").strip(),
            candle_close_delay_seconds=int(
                os.getenv("CANDLE_CLOSE_DELAY_SECONDS", "3")
            ),
            api_lag_seconds=int(os.getenv("API_LAG_SECONDS", "2")),
            bootstrap_days=int(os.getenv("BOOTSTRAP_DAYS", "60")),
            fetch_overlap_minutes=int(os.getenv("FETCH_OVERLAP_MINUTES", "3")),
            max_gap_reports=int(os.getenv("MAX_GAP_REPORTS", "20")),
            level_lookback_days=int(os.getenv("LEVEL_LOOKBACK_DAYS", "60")),
            level_min_history_days=int(os.getenv("LEVEL_MIN_HISTORY_DAYS", "10")),
            level_range_mode=os.getenv("LEVEL_RANGE_MODE", "Median"),
            min_segment_move_pct=float(os.getenv("MIN_SEGMENT_MOVE_PCT", "0.5")),
            min_green_candles=int(os.getenv("MIN_GREEN_CANDLES", "5")),
            min_red_candles=int(os.getenv("MIN_RED_CANDLES", "5")),
            breakout_buffer=float(os.getenv("BREAKOUT_BUFFER", "0")),
            ema50_tolerance_points=float(os.getenv("EMA50_TOLERANCE_POINTS", "20")),
            order_execution_enabled=_bool("ORDER_EXECUTION_ENABLED", False),
            delta_environment=os.getenv("DELTA_ENVIRONMENT", "india_testnet").strip(),
            delta_api_key=os.getenv("DELTA_API_KEY", "").strip(),
            delta_api_secret=os.getenv("DELTA_API_SECRET", "").strip(),
            delta_raise_for_status=_bool("DELTA_RAISE_FOR_STATUS", True),
            risk_pct_per_trade=float(os.getenv("RISK_PCT_PER_TRADE", "1.0")),
            leverage=int(os.getenv("LEVERAGE", "10")),
            reward_risk_ratio=float(os.getenv("REWARD_RISK_RATIO", "2.0")),
            sl_max_risk_pct=float(os.getenv("SL_MAX_RISK_PCT", "0.5")),
            sl_ema5_buffer_points=float(os.getenv("SL_EMA5_BUFFER_POINTS", "20")),
        )
        value.validate()
        return value

    def validate(self) -> None:
        if not 0 <= self.candle_close_delay_seconds <= 59:
            raise ValueError(
                "CANDLE_CLOSE_DELAY_SECONDS must be between 0 and 59"
            )
        if not 0 <= self.api_lag_seconds <= 30:
            raise ValueError("API_LAG_SECONDS must be between 0 and 30")
        if self.candle_close_delay_seconds < self.api_lag_seconds:
            raise ValueError(
                "CANDLE_CLOSE_DELAY_SECONDS must be greater than or equal to "
                "API_LAG_SECONDS"
            )
        if self.bootstrap_days < 3:
            raise ValueError("BOOTSTRAP_DAYS must be at least 3")
        if self.order_execution_enabled:
            if not self.delta_api_key or not self.delta_api_secret:
                raise ValueError(
                    "DELTA_API_KEY and DELTA_API_SECRET are required when "
                    "ORDER_EXECUTION_ENABLED=true"
                )
            if not 0 < self.risk_pct_per_trade <= 100:
                raise ValueError("RISK_PCT_PER_TRADE must be between 0 and 100")
            if not 1 <= self.leverage <= 100:
                raise ValueError("LEVERAGE must be between 1 and 100")
            if self.reward_risk_ratio <= 0:
                raise ValueError("REWARD_RISK_RATIO must be greater than 0")
            if not 0 < self.sl_max_risk_pct <= 100:
                raise ValueError("SL_MAX_RISK_PCT must be between 0 and 100")

    @property
    def one_minute_path(self) -> Path:
        return self.data_dir / f"{self.symbol}_1m.parquet"

    @property
    def five_minute_path(self) -> Path:
        return self.data_dir / f"{self.symbol}_5m.parquet"

    @property
    def fifteen_minute_path(self) -> Path:
        return self.data_dir / f"{self.symbol}_15m.parquet"
