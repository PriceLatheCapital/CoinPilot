"""ema_segment settings. Global keys first, then one block per symbol.

Defaults are the old live bot's defaults (app/config.py). If your old .env
overrode any of them (MIN_SEGMENT_MOVE_PCT, EMA50_TOLERANCE_POINTS, ...),
`python -m tools.migrate_env` copies those values in here for you.
"""

ema_segment_config_dict = {
    "trade_not_allowed_after": None,      # 24/7 market
    "BTCUSD": {
        # --- entry (app/strategy/segment_strategy.py) ---
        "min_segment_move_pct": 0.5,
        "min_green_candles": 5,
        "min_red_candles": 5,
        "breakout_buffer": 0.0,
        "ema50_tolerance_points": 20.0,
        # --- stop / target (points = USD on BTCUSD) ---
        "sl_ema5_buffer_points": 20.0,    # stop sits this far beyond the 5m EMA200
        "sl_min_points": 300.0,           # stop distance clamped to 300..500
        "sl_max_points": 500.0,
        "reward_risk_ratio": 3.5,         # final target = 3.5 x risk ...
        "tp_min_points": 1000.0,          # ... but at least 1000 points
        "tp_max_points": 2000.0,          # ... and at most 2000 points
        # --- trailing exit ---
        "trail_activate_points": 1000.0,  # once price has moved this far in favour,
        "trail_ema": "EMA9",              # exit on a 5m close beyond the 5m EMA9
        # --- order ---
        "leverage": 10,
    },
}
