"""ema_pullback settings (research strategy, not in live_config). Global keys first, then one block per symbol."""

ema_pullback_config_dict = {
    "trade_not_allowed_after": None,      # 24/7 market
    "BTCUSD": {
        # --- trend + touch (1m EMAs) ---
        "impulse_points": 800.0,          # strong move first: price must get this far beyond the 1m EMA200
                                          # (since it last touched it) before a pullback counts; None = old setup
        "max_touches": 1,                 # pullback entries per EMA200 segment (impulse mode)
        "touch_ema": "EMA50",             # "EMA50" or "EMA200": the line price pulls back to
        "touch_tolerance_points": 5.0,    # a bar within this many points of the EMA counts as a touch
        "fresh_bars": 30,                 # the previous N 1m bars stayed clear of the EMA (a real pullback)
        "min_ema_gap_points": 0.0,        # trend = EMA50 beyond EMA200 by at least this
        "filter_5m": True,                # also need 5m close beyond 5m EMA50 beyond 5m EMA200
        # --- stop / target (points = USD on BTCUSD) ---
        "sl_buffer_points": 10.0,         # stop beyond the touch bar's extreme / the EMA by this
        "sl_min_points": 800.0,           # a tighter stop is widened to this (costs ~130 pts round trip)
        "sl_max_points": 1500.0,           # a wider stop skips the signal
        "reward_risk_ratio": 3.0,
        "max_hold_minutes": 1440,         # close at market after this long
        # --- order ---
        "leverage": 10,
    },
}
