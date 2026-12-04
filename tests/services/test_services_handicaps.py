"""Behavior of get_handicap_index_data, reconciled in #301 (PR 4).

The app/services/handicaps.py version (formerly app/tasks/handicaps.py) is
the single implementation. Its behavior:
- the active record covers [min_date, max_date]
- the pending record starts the day after max_date
- when there are pending rounds, they are topped up with the most recent
  active rounds, up to `limit` rounds in total (#316)

Score differentials in these tests are chosen so the resulting index shows
which rounds were used: APLHandicapSystem gives 4.8 for [.., 5.0, ..] records
of three rounds, and 19.2 when the 5.0 round is left out.
"""

import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.models.handicap import HandicapIndexData
from app.services.handicaps import get_handicap_index_data
from app.utilities.apl_handicap_system import APLHandicapSystem
from tests.scoring_records import ScoringRecord, days_ago, today


@pytest.fixture()
def record(session: Session) -> ScoringRecord:
    return ScoringRecord(session)


def index(record: list[float]) -> float:
    return APLHandicapSystem().compute_handicap_index(record=record)


def handicap_data(session: Session, record: ScoringRecord, **kwargs):
    kwargs.setdefault("min_date", days_ago(365))
    return get_handicap_index_data(
        session=session, golfer_id=record.golfer.id, **kwargs
    )


def test_active_index_from_active_window(session: Session, record: ScoringRecord):
    for days, differential in ((40, 20.0), (60, 30.0), (80, 5.0)):
        record.add_round(days_ago(days), differential)

    data = handicap_data(session, record, max_date=days_ago(30), limit=3)

    assert data.active_handicap_index == index([20.0, 30.0, 5.0]) == 4.8
    assert data.pending_handicap_index is None


def test_round_on_max_date_is_active_not_pending(
    session: Session, record: ScoringRecord
):
    max_date = days_ago(30)
    on_max_date = record.add_round(max_date, 5.0)
    record.add_round(days_ago(60), 20.0)
    record.add_round(days_ago(90), 30.0)

    data = handicap_data(
        session, record, max_date=max_date, limit=3, include_rounds=True
    )

    assert on_max_date.id in [r.round_id for r in data.active_rounds]
    assert data.pending_rounds == []
    assert data.pending_handicap_index is None


def test_pending_rounds_topped_up_from_full_active_record(
    session: Session, record: ScoringRecord
):
    # Active record is full (limit=3): pending record is the pending round
    # plus the two most recent active rounds.
    record.add_round(days_ago(60), 20.0)
    record.add_round(days_ago(90), 30.0)
    record.add_round(days_ago(120), 40.0)
    pending = record.add_round(days_ago(10), 5.0)

    data = handicap_data(
        session, record, max_date=days_ago(30), limit=3, include_rounds=True
    )

    assert [r.round_id for r in data.pending_rounds] == [pending.id]
    assert data.active_handicap_index == index([20.0, 30.0, 40.0])
    assert data.pending_handicap_index == index([5.0, 20.0, 30.0]) == 4.8


def test_pending_rounds_topped_up_from_partial_active_record(
    session: Session, record: ScoringRecord
):
    # Fewer active rounds than `limit`: all of them are kept (#316)
    record.add_round(days_ago(60), 20.0)
    record.add_round(days_ago(90), 5.0)
    record.add_round(days_ago(10), 30.0)  # pending

    data = handicap_data(session, record, max_date=days_ago(30), limit=5)

    assert data.pending_handicap_index == index([30.0, 20.0, 5.0]) == 4.8


def test_pending_rounds_topped_up_to_limit(session: Session, record: ScoringRecord):
    # Two pending rounds and two active rounds with limit 3: the oldest active
    # round (the 5.0) is left out
    record.add_round(days_ago(60), 20.0)
    record.add_round(days_ago(90), 5.0)
    record.add_round(days_ago(10), 30.0)  # pending
    record.add_round(days_ago(5), 25.0)  # pending

    data = handicap_data(session, record, max_date=days_ago(30), limit=3)

    assert data.pending_handicap_index == index([25.0, 30.0, 20.0])
    assert data.pending_handicap_index != index([25.0, 30.0, 20.0, 5.0])


def test_no_pending_window_when_max_date_is_today(
    session: Session, record: ScoringRecord
):
    record.add_round(today(), 5.0)
    record.add_round(days_ago(30), 20.0)

    data = handicap_data(session, record, max_date=today(), include_rounds=True)

    assert data.pending_rounds == []
    assert data.pending_handicap_index is None


def test_rounds_omitted_unless_requested(session: Session, record: ScoringRecord):
    record.add_round(days_ago(60), 20.0)
    record.add_round(days_ago(10), 5.0)

    data = handicap_data(session, record, max_date=days_ago(30))

    assert data.active_rounds == []
    assert data.pending_rounds == []
    assert data.active_handicap_index is not None


def test_no_rounds(session: Session, record: ScoringRecord):
    data = handicap_data(session, record, max_date=days_ago(30))

    assert isinstance(data, HandicapIndexData)
    assert data.active_handicap_index is None
    assert data.pending_handicap_index is None


def test_handicap_index_endpoint_uses_reconciled_behavior(
    session: Session, record: ScoringRecord, client_unauthorized: TestClient
):
    # Before #301 PR 4 the endpoint counted a round on max_date as pending too.
    max_date = days_ago(30)
    record.add_round(max_date, 5.0)
    record.add_round(days_ago(60), 20.0)

    response = client_unauthorized.get(
        f"/handicaps/handicap-index/id={record.golfer.id}",
        params={
            "min_date": days_ago(365).isoformat(),
            "max_date": max_date.isoformat(),
            "include_rounds": True,
        },
    )

    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert len(data["active_rounds"]) == 2
    assert data["pending_rounds"] == []
    assert data["pending_handicap_index"] is None
