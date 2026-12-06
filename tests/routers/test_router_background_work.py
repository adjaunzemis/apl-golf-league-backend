"""Schedule initialization and handicap updates, end to end through the API.

These endpoints do long-running database work (the handicap update runs as a
background task). They are pinned here before moving that work off the event
loop (#325).
"""

from datetime import datetime, timezone

import pytest
from fastapi import status
from sqlmodel import Session, select

from app.api import app
from app.dependencies import get_current_user
from app.models.flight import Flight
from app.models.flight_team_link import FlightTeamLink
from app.models.golfer import Golfer
from app.models.match import Match
from app.models.team import Team
from app.models.user import User
from app.utilities.apl_handicap_system import APLHandicapSystem
from tests.scoring_records import ScoringRecord, days_ago

# --- Schedule initialization ---------------------------------------------------


@pytest.fixture()
def flight_id(session: Session) -> int:
    flight = Flight(
        name="Scheduled",
        year=2024,
        secretary="Sec",
        signup_start_date=datetime(2024, 3, 1, tzinfo=timezone.utc),
        signup_stop_date=datetime(2024, 4, 1, tzinfo=timezone.utc),
        start_date=datetime(2024, 5, 1, tzinfo=timezone.utc),
        weeks=18,
    )
    teams = [Team(name=f"Team {n}") for n in range(5)]
    session.add_all([flight, *teams])
    session.flush()
    session.add_all([FlightTeamLink(flight_id=flight.id, team_id=t.id) for t in teams])
    session.commit()
    return flight.id


def matches(session: Session, flight_id: int) -> list[Match]:
    return list(session.exec(select(Match).where(Match.flight_id == flight_id)).all())


def test_initialize_schedule(flight_id: int, session: Session, client_admin):
    response = client_admin.post(
        "/flights/initialize-schedule", json={"flight_id": flight_id}
    )

    assert response.status_code == status.HTTP_200_OK
    assert len(response.json()) == 18  # one row per week
    session.rollback()  # committed changes survive a rollback
    assert {m.week for m in matches(session, flight_id)} == set(range(1, 19))


def test_initialize_schedule_dry_run(flight_id: int, session: Session, client_admin):
    response = client_admin.post(
        "/flights/initialize-schedule", json={"flight_id": flight_id, "dry_run": True}
    )

    assert response.status_code == status.HTTP_200_OK
    assert matches(session, flight_id) == []


def test_initialize_schedule_with_bye_weeks(
    flight_id: int, session: Session, client_admin
):
    team_id = session.exec(
        select(FlightTeamLink.team_id).where(FlightTeamLink.flight_id == flight_id)
    ).first()
    response = client_admin.post(
        "/flights/initialize-schedule",
        json={
            "flight_id": flight_id,
            "bye_weeks_by_team": f'{{"{team_id}": 3}}',
            "dry_run": True,
        },
    )

    assert response.status_code == status.HTTP_200_OK


def test_initialize_schedule_unknown_flight(client_admin):
    response = client_admin.post(
        "/flights/initialize-schedule", json={"flight_id": 99999}
    )

    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json() == {"detail": "Unable to find flight with id=99999"}


def test_initialize_schedule_requires_login(flight_id: int, client_unauthorized):
    response = client_unauthorized.post(
        "/flights/initialize-schedule", json={"flight_id": flight_id, "dry_run": True}
    )

    assert response.status_code == status.HTTP_401_UNAUTHORIZED


def test_initialize_schedule_requires_permission(flight_id: int, client_non_admin):
    response = client_non_admin.post(
        "/flights/initialize-schedule", json={"flight_id": flight_id, "dry_run": True}
    )

    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert response.json()["detail"] == (
        "User not authorized to initialize flight schedules"
    )


def test_initialize_schedule_edit_flights_permission(
    flight_id: int, session: Session, client_unauthorized
):
    app.dependency_overrides[get_current_user] = lambda: User(
        username="secretary", is_admin=False, edit_flights=True, disabled=False
    )
    response = client_unauthorized.post(
        "/flights/initialize-schedule", json={"flight_id": flight_id}
    )

    assert response.status_code == status.HTTP_200_OK
    session.rollback()  # committed changes survive a rollback
    assert len(matches(session, flight_id)) > 0


# --- Handicap updates ----------------------------------------------------------


@pytest.fixture()
def record(session: Session) -> ScoringRecord:
    record = ScoringRecord(session)
    for days, differential in ((40, 20.0), (60, 30.0), (80, 5.0)):
        record.add_round(days_ago(days), differential)
    return record


def update_request(**kwargs) -> dict:
    return {
        "prior_update_end": days_ago(100).isoformat(),
        "update_end": days_ago(10).isoformat(),
        **kwargs,
    }


def test_update_handicaps(record: ScoringRecord, session: Session, client_admin):
    response = client_admin.post("/handicaps/update-handicaps", json=update_request())

    assert response.status_code == status.HTTP_202_ACCEPTED
    assert response.json() == {
        "golfer_id": None,
        "update_end": days_ago(10).isoformat().replace("+00:00", "Z"),
        "prior_update_end": days_ago(100).isoformat().replace("+00:00", "Z"),
        "force_update": False,
        "dry_run": False,
    }
    # TestClient runs background tasks before returning the response
    session.rollback()
    session.expire_all()
    expected = APLHandicapSystem().compute_handicap_index(record=[20.0, 30.0, 5.0])
    assert session.get(Golfer, record.golfer.id).handicap_index == expected


def test_update_handicaps_dry_run(
    record: ScoringRecord, session: Session, client_admin
):
    response = client_admin.post(
        "/handicaps/update-handicaps", json=update_request(dry_run=True)
    )

    assert response.status_code == status.HTTP_202_ACCEPTED
    assert response.json()["dry_run"] is True
    session.rollback()
    session.expire_all()
    assert session.get(Golfer, record.golfer.id).handicap_index is None


def test_update_handicaps_non_admin(record: ScoringRecord, client_non_admin):
    response = client_non_admin.post(
        "/handicaps/update-handicaps", json=update_request()
    )

    assert response.status_code == status.HTTP_403_FORBIDDEN


def test_update_handicaps_requires_login(record: ScoringRecord, client_unauthorized):
    response = client_unauthorized.post(
        "/handicaps/update-handicaps", json=update_request()
    )

    assert response.status_code == status.HTTP_401_UNAUTHORIZED
