# ema_segment — rules in plain English

Timeframes: signals on closed 15-minute bars, entries and exits on closed 1-minute bars.
All bars are built from Delta 1-minute candles, start-labelled, UTC.

## Entry
1. A 15m bar that touches EMA200(15m) starts a segment. Close >= EMA200 → long segment, else short.
2. The segment is valid once: max move from the EMA200 touch >= `min_segment_move_pct`,
   at least `min_green_candles` (long) / `min_red_candles` (short) candles of that colour,
   and EMA50 above EMA200 (long) / below (short).
3. In a valid segment, a green (long) / red (short) 15m bar within `ema50_tolerance_points`
   of EMA50 becomes the signal candle. A later qualifying candle with a lower high (long) /
   higher low (short) replaces it.
4. From the close of the signal candle, the first 1m bar that CLOSES above the signal high
   (+`breakout_buffer`) for a long, or below the signal low for a short, triggers the entry
   at that 1m close. A new EMA200 touch cancels everything.
5. No new entry while this strategy already holds a position in the symbol.

## Exit
Points are price points (USD on BTCUSD).
- Stop: `sl_ema5_buffer_points` beyond the 5m EMA200 at entry, with the distance from
  entry clamped to `sl_min_points`..`sl_max_points` (300..500). If the 5m EMA200 is
  already past entry, the stop is the 300-point minimum.
- Final target: `reward_risk_ratio` (3.5) × stop distance, at least `tp_min_points` (1000)
  and at most `tp_max_points` (2000). With a 300..500 stop this lands at 1050..1750.
- Trailing: once price has moved `trail_activate_points` (1000) in favour since entry,
  every closed 5m bar is checked. A close below the 5m EMA9 (long) / above it (short)
  exits at that close; otherwise the trade runs on toward the final target.
- Stop and target are checked on every closed 1m bar from the bar after entry; if one bar
  touches both, the stop is assumed first. In paper/live the exchange bracket order holds
  the stop and final target, and the engine sends the trailing exit as a reduce-only close.
