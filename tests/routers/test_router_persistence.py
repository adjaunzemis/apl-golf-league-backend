import pytest

"""Checks that write endpoints commit their changes.

Repository functions in `app.database` only flush; the router owns the
transaction and must commit. Router tests share one session with the app, so
an uncommitted change would still be visible to them. Each test here calls
`session.rollback()` after the request: committed changes survive it,
uncommitted ones do not.
"""

from fastapi import status
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.dependencies import pwd_context
from app.models.flight import FlightFreeAgent, FlightFreeAgentCadence
from app.models.golfer import Golfer, GolferAffiliation
from app.models.season import Season
from app.models.substitute import Substitute
from app.models.tournament import TournamentFreeAgent
from app.models.user import User

pytestmark = pytest.mark.usefixtures("base_records")


def test_create_season_is_committed(session: Session, client_admin: TestClient):
    response = client_admin.post("/seasons/", json={"year": 2026})
    assert response.status_code == status.HTTP_201_CREATED
    session.rollback()
    assert session.exec(select(Season).where(Season.year == 2026)).one_or_none()


def test_set_active_season_is_committed(session: Session, client_admin: TestClient):
    session.add(Season(year=2024, is_active=True))
    session.add(Season(year=2025, is_active=False))
    session.commit()

    response = client_admin.patch("/seasons/active/2025")
    assert response.status_code == status.HTTP_200_OK
    session.rollback()
    seasons = {s.year: s.is_active for s in session.exec(select(Season)).all()}
    assert seasons == {2024: False, 2025: True}


def test_delete_season_is_committed(session: Session, client_admin: TestClient):
    session.add(Season(year=2025, is_active=False))
    session.commit()

    response = client_admin.delete("/seasons/2025")
    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert response.content == b""
    session.rollback()
    assert session.exec(select(Season)).all() == []


def test_create_golfer_is_committed(session: Session, client_unauthorized: TestClient):
    response = client_unauthorized.post(
        "/golfers/",
        json={
            "name": "Test Golfer",
            "affiliation": GolferAffiliation.APL_EMPLOYEE,
            "email": "test@email.com",
        },
    )
    assert response.status_code == status.HTTP_201_CREATED
    session.rollback()
    assert session.get(Golfer, response.json()["id"]) is not None


def test_update_golfer_is_committed(session: Session, client_admin: TestClient):
    golfer = Golfer(name="Old Name", affiliation=GolferAffiliation.APL_EMPLOYEE)
    session.add(golfer)
    session.commit()

    response = client_admin.patch(f"/golfers/{golfer.id}", json={"name": "New Name"})
    assert response.status_code == status.HTTP_200_OK
    session.rollback()
    assert session.get(Golfer, golfer.id).name == "New Name"


def test_delete_golfer_is_committed(session: Session, client_admin: TestClient):
    golfer = Golfer(name="Test Golfer", affiliation=GolferAffiliation.APL_EMPLOYEE)
    session.add(golfer)
    session.commit()
    golfer_id = golfer.id

    response = client_admin.delete(f"/golfers/{golfer_id}")
    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert response.content == b""
    session.rollback()
    assert session.get(Golfer, golfer_id) is None


def test_create_substitute_is_committed(
    session: Session, client_unauthorized: TestClient
):
    response = client_unauthorized.post(
        "/substitutes/", json={"flight_id": 1, "golfer_id": 5, "division_id": 1}
    )
    assert response.status_code == status.HTTP_201_CREATED
    session.rollback()
    assert session.exec(select(Substitute)).one_or_none() is not None


def test_delete_substitute_is_committed(session: Session, client_admin: TestClient):
    session.add(Substitute(flight_id=1, golfer_id=1, division_id=1))
    session.commit()

    response = client_admin.delete("/substitutes/?flight_id=1&golfer_id=1")
    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert response.content == b""
    session.rollback()
    assert session.exec(select(Substitute)).all() == []


def test_create_flight_free_agent_is_committed(
    session: Session, client_unauthorized: TestClient
):
    response = client_unauthorized.post(
        "/free-agents/flight/",
        json={
            "flight_id": 1,
            "golfer_id": 5,
            "division_id": 1,
            "cadence": FlightFreeAgentCadence.WEEKLY,
        },
    )
    assert response.status_code == status.HTTP_201_CREATED
    session.rollback()
    assert session.exec(select(FlightFreeAgent)).one_or_none() is not None


def test_delete_flight_free_agent_is_committed(
    session: Session, client_admin: TestClient
):
    session.add(
        FlightFreeAgent(
            flight_id=1,
            golfer_id=1,
            division_id=1,
            cadence=FlightFreeAgentCadence.WEEKLY,
        )
    )
    session.commit()

    response = client_admin.delete("/free-agents/flight/?flight_id=1&golfer_id=1")
    assert response.status_code == status.HTTP_204_NO_CONTENT
    session.rollback()
    assert session.exec(select(FlightFreeAgent)).all() == []


def test_create_tournament_free_agent_is_committed(
    session: Session, client_unauthorized: TestClient
):
    response = client_unauthorized.post(
        "/free-agents/tournament/",
        json={"tournament_id": 1, "golfer_id": 5, "division_id": 1},
    )
    assert response.status_code == status.HTTP_201_CREATED
    session.rollback()
    assert session.exec(select(TournamentFreeAgent)).one_or_none() is not None


def test_delete_tournament_free_agent_is_committed(
    session: Session, client_admin: TestClient
):
    session.add(TournamentFreeAgent(tournament_id=1, golfer_id=1, division_id=1))
    session.commit()

    response = client_admin.delete(
        "/free-agents/tournament/?tournament_id=1&golfer_id=1"
    )
    assert response.status_code == status.HTTP_204_NO_CONTENT
    session.rollback()
    assert session.exec(select(TournamentFreeAgent)).all() == []


def test_change_password_is_committed(session: Session, client_admin: TestClient):
    session.add(
        User(username="test_user", hashed_password=pwd_context.hash("old_password"))
    )
    session.commit()

    response = client_admin.post(
        "/users/change-password",
        data={
            "username": "test_user",
            "password": "old_password",
            "client_secret": "new_password",
        },
    )
    assert response.status_code == status.HTTP_200_OK
    session.rollback()
    user = session.exec(select(User).where(User.username == "test_user")).one()
    assert pwd_context.verify("new_password", user.hashed_password)
