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
Points are price points (USD on BTCUSD). R = the stop distance in points.
- Stop: `sl_ema5_buffer_points` (20) beyond the 5m EMA200 at entry, with the distance from
  entry clamped to `sl_min_points`..`sl_max_points` (300..500). If the 5m EMA200 is
  already past entry, the stop is the 300-point minimum.
- Partial target: at `partial_exit_r` (1.5R) close `partial_exit_fraction` (50%) of the
  position, then move the stop on the rest to cost (the entry price; fees not included).
  With a 300..500 stop the partial lands 450..750 points from entry.
- Final target: the rest exits at `reward_risk_ratio` (2.5R), 750..1250 points from entry.
  No floor, no cap and no trailing exit any more.
- Every closed 1m bar from the bar after entry is checked by `strategy_exits_bt.check_scale_out`,
  the same function in the backtest and in the live engine. If one bar touches the stop and a
  target, the stop is assumed first. If one bar reaches both 1.5R and 2.5R, both halves exit on
  that bar at their levels. The stop at cost is first checked on the bar AFTER the partial.
- A position of 1 contract cannot be split: the partial is skipped (rejected as "nothing to
  close") but the stop still moves to cost and the whole contract runs to 2.5R.
- Restarts: the partial level is rebuilt from entry and the original stop, and whether the
  partial already happened is read from the 1m bars since entry.
- In paper/live the exchange bracket order holds the original stop and the 2.5R target; the
  engine sends the 1.5R partial and the stop-at-cost exit as reduce-only market closes.
  (Execution is signal mode for now, where everything is simulated exactly like the backtest.)

Exit reasons in the trade log: `stop_loss`, `partial_target`, `stop_at_cost`, `take_profit`.
Runs saved before 2026-10-15 used the old exits (3.5R target clamped to 1500..2000 points and a
5m EMA9 trailing exit after +1000 points); their reason `trailing_ema9` only appears there.
