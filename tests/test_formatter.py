from app.notifications.formatter import format_daily_levels


def test_daily_message_contains_all_levels():
    levels = {
        "date": "2026-01-01",
        "session_open": 100,
        "base_range": 20,
        "ranges_used": 10,
        "R1_up": 105,
        "R1_down": 95,
        "R2_up": 107,
        "R2_down": 93,
        "R3_up": 112.6,
        "R3_down": 87.4,
        "R4_up": 114.8,
        "R4_down": 85.2,
        "R5_up": 117,
        "R5_down": 83,
    }
    message = format_daily_levels("BTCUSD", levels)
    for name in ("R1", "R2", "R3", "R4", "R5"):
        assert name in message
