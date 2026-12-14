from datetime import date, datetime, timezone

import pytest

from app.utilities import dates
from app.utilities.dates import default_handicap_window


def pin_now(monkeypatch: pytest.MonkeyPatch, now: datetime) -> None:
    monkeypatch.setattr(dates, "utc_now", lambda: now)


def test_utc_now_is_timezone_aware():
    assert dates.utc_now().tzinfo == timezone.utc


@pytest.mark.parametrize(
    "now, expected_min_date, expected_max_date",
    [
        (
            datetime(2026, 12, 1, 15, 30, tzinfo=timezone.utc),
            datetime(2024, 1, 1, tzinfo=timezone.utc),
            datetime(2026, 12, 2, tzinfo=timezone.utc),
        ),
        # Last day of the year: max_date rolls over to January 1
        (
            datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc),
            datetime(2024, 1, 1, tzinfo=timezone.utc),
            datetime(2027, 1, 1, tzinfo=timezone.utc),
        ),
        # First day of the year: min_date moves forward a year
        (
            datetime(2027, 1, 1, 0, 0, tzinfo=timezone.utc),
            datetime(2025, 1, 1, tzinfo=timezone.utc),
            datetime(2027, 1, 2, tzinfo=timezone.utc),
        ),
        # Leap day
        (
            datetime(2028, 2, 29, 12, 0, tzinfo=timezone.utc),
            datetime(2026, 1, 1, tzinfo=timezone.utc),
            datetime(2028, 3, 1, tzinfo=timezone.utc),
        ),
    ],
)
def test_default_handicap_window(
    monkeypatch: pytest.MonkeyPatch,
    now: datetime,
    expected_min_date: datetime,
    expected_max_date: datetime,
):
    pin_now(monkeypatch, now)

    assert default_handicap_window() == (expected_min_date, expected_max_date)


def test_default_handicap_window_is_utc(monkeypatch: pytest.MonkeyPatch):
    pin_now(monkeypatch, datetime(2026, 6, 15, 12, tzinfo=timezone.utc))

    min_date, max_date = default_handicap_window()

    assert min_date.tzinfo == timezone.utc
    assert max_date.tzinfo == timezone.utc


def test_default_handicap_window_follows_the_clock(monkeypatch: pytest.MonkeyPatch):
    # Computed on each call, not frozen at import time (#331)
    pin_now(monkeypatch, datetime(2026, 12, 1, tzinfo=timezone.utc))
    first = default_handicap_window()
    pin_now(monkeypatch, datetime(2026, 12, 20, tzinfo=timezone.utc))
    second = default_handicap_window()

    assert first[1] == datetime(2026, 12, 2, tzinfo=timezone.utc)
    assert second[1] == datetime(2026, 12, 21, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    "day, expected",
    [
        ((2026, 7, 1), datetime(2026, 7, 1, 4, tzinfo=timezone.utc)),  # EDT
        ((2026, 1, 15), datetime(2026, 1, 15, 5, tzinfo=timezone.utc)),  # EST
        # Clocks change at 2am, so midnight is still on the old time
        ((2026, 3, 8), datetime(2026, 3, 8, 5, tzinfo=timezone.utc)),
        ((2026, 11, 1), datetime(2026, 11, 1, 4, tzinfo=timezone.utc)),
    ],
)
def test_league_midnight(day, expected):
    assert dates.league_midnight(date(*day)) == expected
    assert dates.league_midnight(date(*day)).tzinfo == timezone.utc
