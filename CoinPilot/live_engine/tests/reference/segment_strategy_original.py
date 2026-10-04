from dataclasses import dataclass, asdict
import pandas as pd
import numpy as np


@dataclass(frozen=True)
class TradeSignal:
    side: str
    touch_200_time: str
    touch_200_price: float
    signal_50_time: str
    entry_time: str
    session_belong: str
    segment_move_pct: float
    green_candles: int
    red_candles: int
    total_candles: int
    previous_1h_up_pct: float
    previous_1h_down_pct: float
    previous_4h_up_pct: float
    previous_4h_down_pct: float
    previous_8h_up_pct: float
    previous_8h_down_pct: float
    ema50_at_entry: float
    ema200_at_entry: float
    entry_price: float
    stop_loss: float

    @property
    def signal_id(self) -> str:
        return (
            f"{self.side}|{self.signal_50_time}|"
            f"{self.entry_time}|{self.entry_price:.8f}"
        )

    def to_dict(self) -> dict:
        return asdict(self)


def _near_touch(
    high: float,
    low: float,
    ema: float,
    tolerance_points: float,
) -> bool:
    return high >= ema - tolerance_points and low <= ema + tolerance_points


def _previous_moves(
    df: pd.DataFrame,
    current_position: int,
    reference_price: float,
) -> dict[str, float]:
    current_time = df.index[current_position]
    previous_data = df.iloc[:current_position]
    output: dict[str, float] = {}

    for hours in (1, 4, 8):
        window = previous_data.loc[
            previous_data.index >= current_time - pd.Timedelta(hours=hours)
        ]
        prefix = f"previous_{hours}h"
        if window.empty:
            output[f"{prefix}_up_pct"] = np.nan
            output[f"{prefix}_down_pct"] = np.nan
            continue

        high = float(window["high"].max())
        low = float(window["low"].min())
        output[f"{prefix}_up_pct"] = (
            (high - reference_price) / reference_price
        ) * 100
        output[f"{prefix}_down_pct"] = (
            (reference_price - low) / reference_price
        ) * 100

    return output


def generate_signals(
    df: pd.DataFrame,
    one_minute_df: pd.DataFrame,
    min_segment_move_pct: float = 0.5,
    min_green_candles: int = 5,
    min_red_candles: int = 5,
    breakout_buffer: float = 0,
    ema50_tolerance_points: float = 20,
) -> list[TradeSignal]:
    required = {
        "open",
        "high",
        "low",
        "close",
        "EMA50",
        "EMA200",
        "session_belong",
    }
    missing = required.difference(df.columns)
    if missing:
        raise ValueError(f"Missing required columns: {sorted(missing)}")

    one_minute_required = {"open", "high", "low", "close"}
    one_minute_missing = one_minute_required.difference(one_minute_df.columns)
    if one_minute_missing:
        raise ValueError(
            f"Missing required 1-minute columns: {sorted(one_minute_missing)}"
        )

    data = df.sort_index()
    one_minute = one_minute_df.sort_index()
    one_minute_index = one_minute.index
    fifteen_index = data.index
    total_candles = len(data)
    signals: list[TradeSignal] = []
    segment = None
    waiting = None

    for i, (timestamp, row) in enumerate(data.iterrows()):
        o, h, l, c = map(
            float,
            (row["open"], row["high"], row["low"], row["close"]),
        )
        ema50 = row["EMA50"]
        ema200 = row["EMA200"]
        if pd.isna(ema50) or pd.isna(ema200):
            continue
        ema50 = float(ema50)
        ema200 = float(ema200)

        touched_200 = h >= ema200 and l <= ema200
        touched_50 = _near_touch(
            h,
            l,
            ema50,
            ema50_tolerance_points,
        )
        green = c > o
        red = c < o

        if touched_200:
            side = "Long" if c >= ema200 else "Short"
            moves = _previous_moves(data, i, ema200)
            segment = {
                "side": side,
                "touch_time": timestamp,
                "touch_price": ema200,
                "highest_high": h,
                "lowest_low": l,
                "green_count": int(green),
                "red_count": int(red),
                "total_candles": 1,
                "max_move_pct": 0.0,
                **moves,
            }
            waiting = None
            continue

        if segment is None:
            continue

        segment["highest_high"] = max(segment["highest_high"], h)
        segment["lowest_low"] = min(segment["lowest_low"], l)
        segment["green_count"] += int(green)
        segment["red_count"] += int(red)
        segment["total_candles"] += 1

        if segment["side"] == "Long":
            move = (
                (segment["highest_high"] - segment["touch_price"])
                / segment["touch_price"]
            ) * 100
            structure_ok = ema50 > ema200
            segment_ok = (
                segment["max_move_pct"] >= min_segment_move_pct
                and segment["green_count"] >= min_green_candles
                and structure_ok
            )
        else:
            move = (
                (segment["touch_price"] - segment["lowest_low"])
                / segment["touch_price"]
            ) * 100
            structure_ok = ema50 < ema200
            segment_ok = (
                segment["max_move_pct"] >= min_segment_move_pct
                and segment["red_count"] >= min_red_candles
                and structure_ok
            )

        segment["max_move_pct"] = max(segment["max_move_pct"], move)

        # Re-evaluate now that max move has been updated.
        if segment["side"] == "Long":
            segment_ok = (
                segment["max_move_pct"] >= min_segment_move_pct
                and segment["green_count"] >= min_green_candles
                and ema50 > ema200
            )
        else:
            segment_ok = (
                segment["max_move_pct"] >= min_segment_move_pct
                and segment["red_count"] >= min_red_candles
                and ema50 < ema200
            )

        if touched_50 and segment_ok and waiting is None:
            if segment["side"] == "Long" and green:
                waiting = {
                    "side": "Long",
                    "signal_time": timestamp,
                    "signal_high": h,
                    "signal_low": l,
                    "segment": segment.copy(),
                }
            elif segment["side"] == "Short" and red:
                waiting = {
                    "side": "Short",
                    "signal_time": timestamp,
                    "signal_high": h,
                    "signal_low": l,
                    "segment": segment.copy(),
                }

        elif waiting is not None:
            if (
                waiting["side"] == "Long"
                and touched_50
                and green
                and h < waiting["signal_high"]
            ):
                waiting.update(
                    signal_time=timestamp,
                    signal_high=h,
                    signal_low=l,
                    segment=segment.copy(),
                )

            elif (
                waiting["side"] == "Short"
                and touched_50
                and red
                and l > waiting["signal_low"]
            ):
                waiting.update(
                    signal_time=timestamp,
                    signal_high=h,
                    signal_low=l,
                    segment=segment.copy(),
                )

        if waiting is None:
            continue

        # Confirm the breakout on 1-minute closes instead of waiting for the
        # next 15-minute candle to finish. A 15-minute candle only tells us
        # the high/low of the *whole* 15 minutes, by which time price has
        # usually already run well past the entry level. Scanning 1-minute
        # closes from the moment this 15-minute candle closes catches the
        # break as soon as it actually happens.
        window_start = timestamp + pd.Timedelta(minutes=15)
        if i + 1 < total_candles:
            window_end = fifteen_index[i + 1] + pd.Timedelta(minutes=15)
        elif not one_minute.empty:
            window_end = one_minute.index.max() + pd.Timedelta(minutes=1)
        else:
            window_end = window_start

        start_pos = one_minute_index.searchsorted(window_start, side="left")
        end_pos = one_minute_index.searchsorted(window_end, side="left")
        window = one_minute.iloc[start_pos:end_pos]

        stored = waiting["segment"]
        if waiting["side"] == "Long":
            entry = waiting["signal_high"] + breakout_buffer
            stop = waiting["signal_low"]
        else:
            entry = waiting["signal_low"] - breakout_buffer
            stop = waiting["signal_high"]

        entry_time = None
        for one_timestamp, one_row in window.iterrows():
            one_close = float(one_row["close"])
            if waiting["side"] == "Long" and one_close > entry:
                entry_time = one_timestamp
                break
            if waiting["side"] == "Short" and one_close < entry:
                entry_time = one_timestamp
                break

        if entry_time is None:
            continue

        signals.append(
            TradeSignal(
                side=waiting["side"],
                touch_200_time=stored["touch_time"].isoformat(),
                touch_200_price=float(stored["touch_price"]),
                signal_50_time=waiting["signal_time"].isoformat(),
                entry_time=entry_time.isoformat(),
                session_belong=str(row["session_belong"]),
                segment_move_pct=float(stored["max_move_pct"]),
                green_candles=int(stored["green_count"]),
                red_candles=int(stored["red_count"]),
                total_candles=int(stored["total_candles"]),
                previous_1h_up_pct=float(stored["previous_1h_up_pct"]),
                previous_1h_down_pct=float(stored["previous_1h_down_pct"]),
                previous_4h_up_pct=float(stored["previous_4h_up_pct"]),
                previous_4h_down_pct=float(stored["previous_4h_down_pct"]),
                previous_8h_up_pct=float(stored["previous_8h_up_pct"]),
                previous_8h_down_pct=float(stored["previous_8h_down_pct"]),
                ema50_at_entry=ema50,
                ema200_at_entry=ema200,
                entry_price=float(entry),
                stop_loss=float(stop),
            )
        )
        segment = None
        waiting = None

    return signals
