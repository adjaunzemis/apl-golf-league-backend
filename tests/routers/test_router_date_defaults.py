"""Default date windows are computed per request, not at import time (#331).

Each test pins "today" to 15 days ago, as if the server had started then,
and checks that a round played 10 days ago is outside the default window.
Moving the clock to the real "today" must bring the round into the window
without restarting the app.
"""

from datetime import datetime

import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.utilities import dates
from tests.scoring_records import ScoringRecord, days_ago


@pytest.fixture()
def record(session: Session) -> ScoringRecord:
    record = ScoringRecord(session)
    record.add_round(days_ago(10), differential=5.0)
    return record


def pin_today(monkeypatch: pytest.MonkeyPatch, today: datetime) -> None:
    monkeypatch.setattr(dates, "utc_now", lambda: today)


def test_scoring_record_default_window_follows_the_clock(
    record: ScoringRecord,
    client_unauthorized: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    url = f"/handicaps/scoring-record/id={record.golfer.id}"

    pin_today(monkeypatch, days_ago(15))
    stale = client_unauthorized.get(url)
    pin_today(monkeypatch, days_ago(0))
    current = client_unauthorized.get(url)

    assert stale.status_code == current.status_code == status.HTTP_200_OK
    assert stale.json() == []
    assert len(current.json()) == 1


def test_handicap_index_default_window_follows_the_clock(
    record: ScoringRecord,
    client_unauthorized: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    url = f"/handicaps/handicap-index/id={record.golfer.id}"
    params = {"include_rounds": True}

    pin_today(monkeypatch, days_ago(15))
    stale = client_unauthorized.get(url, params=params)
    pin_today(monkeypatch, days_ago(0))
    current = client_unauthorized.get(url, params=params)

    assert stale.status_code == current.status_code == status.HTTP_200_OK
    # A stale max_date leaves the recent round in the pending record
    assert stale.json()["active_rounds"] == []
    assert len(stale.json()["pending_rounds"]) == 1
    assert len(current.json()["active_rounds"]) == 1
    assert current.json()["pending_rounds"] == []


def test_handicap_index_explicit_dates_override_defaults(
    record: ScoringRecord,
    client_unauthorized: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    pin_today(monkeypatch, days_ago(15))

    response = client_unauthorized.get(
        f"/handicaps/handicap-index/id={record.golfer.id}",
        params={
            "min_date": days_ago(365).isoformat(),
            "max_date": days_ago(0).isoformat(),
            "include_rounds": True,
        },
    )

    assert response.status_code == status.HTTP_200_OK
    assert len(response.json()["active_rounds"]) == 1


def test_handicap_index_default_min_date(
    session: Session,
    client_unauthorized: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    # min_date defaults to January 1 two years ago: a round played in the
    # December before that is left out, one played in that January is kept
    record = ScoringRecord(session)
    now = days_ago(0)
    record.add_round(now.replace(year=now.year - 3, month=12, day=31), 5.0)
    record.add_round(now.replace(year=now.year - 2, month=1, day=2), 10.0)
    pin_today(monkeypatch, now)

    response = client_unauthorized.get(
        f"/handicaps/handicap-index/id={record.golfer.id}",
        params={"include_rounds": True},
    )

    assert response.status_code == status.HTTP_200_OK
    active_rounds = response.json()["active_rounds"]
    assert len(active_rounds) == 1
    assert active_rounds[0]["score_differential"] == 10.0


def test_read_golfer_default_window_follows_the_clock(
    record: ScoringRecord,
    client_unauthorized: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    url = f"/golfers/{record.golfer.id}"

    pin_today(monkeypatch, days_ago(15))
    stale = client_unauthorized.get(url)
    pin_today(monkeypatch, days_ago(0))
    current = client_unauthorized.get(url)

    assert stale.status_code == current.status_code == status.HTTP_200_OK
    assert stale.json()["handicap_index_data"]["active_rounds"] == []
    assert len(current.json()["handicap_index_data"]["active_rounds"]) == 1


def test_read_golfers_default_window_follows_the_clock(
    record: ScoringRecord,
    client_unauthorized: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    pin_today(monkeypatch, days_ago(15))
    stale = client_unauthorized.get("/golfers/")
    pin_today(monkeypatch, days_ago(0))
    current = client_unauthorized.get("/golfers/")

    assert stale.status_code == current.status_code == status.HTTP_200_OK
    [stale_golfer] = stale.json()["golfers"]
    [current_golfer] = current.json()["golfers"]
    assert stale_golfer["handicap_index_data"]["active_handicap_index"] is None
    assert current_golfer["handicap_index_data"]["active_handicap_index"] is not None
