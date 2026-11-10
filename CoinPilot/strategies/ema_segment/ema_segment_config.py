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
        # --- stop (points = USD on BTCUSD) ---
        "sl_ema5_buffer_points": 20.0,    # stop sits this far beyond the 5m EMA200 ...
        "sl_min_points": 300.0,           # ... its distance R clamped to 300..500
        "sl_max_points": 500.0,
        # --- exits: scale out ---
        "partial_exit_r": 1.5,            # at 1.5R book ...
        "partial_exit_fraction": 0.5,     # ... 50% of the position, then stop -> cost (entry)
        "reward_risk_ratio": 2.5,         # the rest exits at 2.5R
        "tp_min_points": 0.0,             # no floor / cap on the final target
        "tp_max_points": None,
        # --- order ---
        "leverage": 10,
    },
}
