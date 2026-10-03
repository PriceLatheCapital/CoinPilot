import logging
import time
from dataclasses import asdict
from datetime import datetime, timezone

import pandas as pd

from app.config import Settings
from app.market_data.candle_pipeline import CandlePipeline
from app.notifications.formatter import format_daily_levels, format_trade_alert
from app.minute_scheduler import next_minute_run_time, seconds_until
from app.notifications.telegram import TelegramClient
from app.storage.json_store import JsonStore
from app.storage.parquet_store import ParquetStore
from app.strategy.indicators import add_emas
from app.strategy.levels import add_daily_levels, latest_daily_level_snapshot
from app.strategy.segment_strategy import generate_signals
from app.strategy.sessions import add_session_column
from app.trading.executor import OrderExecutor


logger = logging.getLogger(__name__)


class LiveEngine:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.pipeline = CandlePipeline(
            symbol=settings.symbol,
            one_minute_path=settings.one_minute_path,
            five_minute_path=settings.five_minute_path,
            fifteen_minute_path=settings.fifteen_minute_path,
            bootstrap_days=settings.bootstrap_days,
            overlap_minutes=settings.fetch_overlap_minutes,
            api_lag_seconds=settings.api_lag_seconds,
            max_gap_reports=settings.max_gap_reports,
        )
        self.telegram = TelegramClient(
            settings.telegram_bot_token,
            settings.telegram_chat_id,
        )
        self.state_store = JsonStore(settings.state_file)
        self.diagnostics_store = JsonStore(settings.diagnostics_file)
        self.order_executor = (
            OrderExecutor(settings) if settings.order_execution_enabled else None
        )

    def _prepare(self, fifteen):
        result = add_daily_levels(
            fifteen,
            lookback=self.settings.level_lookback_days,
            min_history=self.settings.level_min_history_days,
            range_mode=self.settings.level_range_mode,
        )
        result = add_emas(result)
        result = add_session_column(result)
        return result

    def run_once(self) -> None:
        pipeline_result, one, five, fifteen = self.pipeline.update()
        logger.info("Pipeline: %s", asdict(pipeline_result))

        if fifteen.empty:
            raise RuntimeError("No fully closed 15-minute candles available")

        prepared = self._prepare(fifteen)
        five_with_ema = add_emas(five) if not five.empty else five
        latest_ema200_5m = None
        if not five_with_ema.empty and not pd.isna(five_with_ema["EMA200"].iloc[-1]):
            latest_ema200_5m = float(five_with_ema["EMA200"].iloc[-1])

        state = self.state_store.load()

        levels = latest_daily_level_snapshot(prepared)
        if state.get("last_daily_levels_date") != levels["date"]:
            self.telegram.send(
                format_daily_levels(self.settings.symbol, levels)
            )
            state["last_daily_levels_date"] = levels["date"]
            self.state_store.save(state)

        signals = generate_signals(
            prepared,
            one,
            min_segment_move_pct=self.settings.min_segment_move_pct,
            min_green_candles=self.settings.min_green_candles,
            min_red_candles=self.settings.min_red_candles,
            breakout_buffer=self.settings.breakout_buffer,
            ema50_tolerance_points=self.settings.ema50_tolerance_points,
        )

        sent = set(state.get("sent_signal_ids", []))

        # First startup after historical bootstrap:
        # record all existing historical signals without sending them.
        if not state.get("signal_history_initialized", False):
            sent.update(signal.signal_id for signal in signals)
            state["signal_history_initialized"] = True
            state["sent_signal_ids"] = list(sent)[-1000:]
            self.state_store.save(state)
            logger.info(
                "Signal history initialized with %s existing signals; "
                "historical alerts were not sent.",
                len(signals),
            )
        else:
            for signal in signals:
                if signal.signal_id in sent:
                    continue

                order_result = None
                if self.order_executor is not None:
                    if latest_ema200_5m is None:
                        logger.warning(
                            "Skipping order for %s: 5-minute EMA200 not ready yet",
                            signal.signal_id,
                        )
                    else:
                        try:
                            order_result = self.order_executor.place(
                                signal, latest_ema200_5m
                            )
                            logger.info(
                                "Order result for %s: %s",
                                signal.signal_id,
                                order_result,
                            )
                        except Exception:
                            logger.exception(
                                "Order placement raised for %s", signal.signal_id
                            )

                self.telegram.send(
                    format_trade_alert(self.settings.symbol, signal, order_result)
                )
                sent.add(signal.signal_id)
                logger.info("Signal sent: %s", signal.signal_id)

            state["sent_signal_ids"] = list(sent)[-1000:]
            self.state_store.save(state)
        self.diagnostics_store.save(
            {
                "last_cycle": asdict(pipeline_result),
                "latest_levels": levels,
                "signals_found": len(signals),
                "sent_signal_count": len(sent),
            }
        )

    def run_forever(self) -> None:
        # Run immediately on startup so the local store is brought up to date.
        # Every later cycle is aligned to the next minute boundary plus the
        # configured exchange-finalization delay.
        while True:
            try:
                self.run_once()

                now = datetime.now(timezone.utc)
                next_run = next_minute_run_time(
                    now,
                    self.settings.candle_close_delay_seconds,
                )
                sleep_seconds = seconds_until(next_run, now)
                logger.info(
                    "Next candle check at %s (in %.1f seconds)",
                    next_run.isoformat(),
                    sleep_seconds,
                )
                time.sleep(sleep_seconds)
            except KeyboardInterrupt:
                logger.info("Stopped")
                return
            except Exception:
                logger.exception("Live cycle failed")
                # Do not create a fast error loop. Retry on the next aligned
                # minute instead of repeatedly calling the exchange.
                now = datetime.now(timezone.utc)
                next_run = next_minute_run_time(
                    now,
                    self.settings.candle_close_delay_seconds,
                )
                try:
                    time.sleep(seconds_until(next_run, now))
                except KeyboardInterrupt:
                    logger.info("Stopped")
                    return

    def print_status(self) -> None:
        output = {}
        for timeframe, path in {
            "1m": self.settings.one_minute_path,
            "5m": self.settings.five_minute_path,
            "15m": self.settings.fifteen_minute_path,
        }.items():
            df = ParquetStore.load(path)
            output[timeframe] = {
                "path": str(path.resolve()),
                "rows": len(df),
                "start": df.index.min().isoformat() if not df.empty else None,
                "end": df.index.max().isoformat() if not df.empty else None,
            }
        print(output)

    def send_telegram_test(self) -> None:
        self.telegram.send(
            f"✅ <b>{self.settings.app_name}</b>\n"
            f"Telegram is working for {self.settings.symbol}."
        )
