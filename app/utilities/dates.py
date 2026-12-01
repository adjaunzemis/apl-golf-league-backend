"""Date helpers that depend on the current time.

Defaults based on "today" must be computed per call, never as function or
`Query` default values: those are evaluated once at import time and go stale
while the server runs (#331).
"""

from datetime import datetime, time, timedelta, timezone


def utc_now() -> datetime:
    """Current time (UTC). Patch this in tests to pin "today"."""
    return datetime.now(timezone.utc)


def default_handicap_window() -> tuple[datetime, datetime]:
    """Default date window for handicap scoring records.

    Returns (min_date, max_date): January 1 two years ago, and midnight
    tomorrow, both UTC.
    """
    today = utc_now().date()
    min_date = datetime(today.year - 2, 1, 1, tzinfo=timezone.utc)
    max_date = datetime.combine(
        today + timedelta(days=1), time.min, tzinfo=timezone.utc
    )
    return min_date, max_date
