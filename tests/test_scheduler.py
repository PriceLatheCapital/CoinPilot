from datetime import datetime, timezone

from app.minute_scheduler import next_minute_run_time, seconds_until


def test_next_run_is_next_minute_plus_delay():
    now = datetime(2026, 7, 29, 13, 25, 29, tzinfo=timezone.utc)
    result = next_minute_run_time(now, delay_seconds=3)
    assert result == datetime(
        2026, 7, 29, 13, 26, 3, tzinfo=timezone.utc
    )


def test_exact_boundary_still_uses_next_minute():
    now = datetime(2026, 7, 29, 13, 26, 0, tzinfo=timezone.utc)
    result = next_minute_run_time(now, delay_seconds=3)
    assert result == datetime(
        2026, 7, 29, 13, 27, 3, tzinfo=timezone.utc
    )


def test_seconds_until_never_negative():
    target = datetime(2026, 7, 29, 13, 26, 3, tzinfo=timezone.utc)
    later = datetime(2026, 7, 29, 13, 26, 4, tzinfo=timezone.utc)
    assert seconds_until(target, later) == 0.0
