from datetime import datetime, timedelta, timezone


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def next_minute_run_time(now: datetime, delay_seconds: int) -> datetime:
    """Return the next minute boundary plus a small publication delay."""
    current = _as_utc(now)
    next_minute = current.replace(second=0, microsecond=0) + timedelta(minutes=1)
    return next_minute + timedelta(seconds=delay_seconds)


def seconds_until(target: datetime, now: datetime) -> float:
    """Return a non-negative sleep duration in seconds."""
    return max(0.0, (_as_utc(target) - _as_utc(now)).total_seconds())
