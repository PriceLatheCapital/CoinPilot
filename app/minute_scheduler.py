from datetime import datetime, timedelta, timezone


def next_minute_run_time(now: datetime, delay_seconds: int) -> datetime:
    """Return the next UTC minute boundary plus a safety delay."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    if not 0 <= delay_seconds <= 59:
        raise ValueError("delay_seconds must be between 0 and 59")

    utc_now = now.astimezone(timezone.utc)
    next_minute = utc_now.replace(second=0, microsecond=0) + timedelta(minutes=1)
    return next_minute + timedelta(seconds=delay_seconds)


def seconds_until(target: datetime, now: datetime) -> float:
    """Return a non-negative sleep duration."""
    if target.tzinfo is None or now.tzinfo is None:
        raise ValueError("target and now must be timezone-aware")
    return max(0.0, (target - now).total_seconds())
