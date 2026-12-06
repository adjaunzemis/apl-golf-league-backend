"""Team sign-up and changes are public only while sign-up is open (#378)."""

from fastapi import status
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.models.flight import Flight
from app.models.golfer import Golfer, GolferAffiliation
from app.models.payment import LeagueDues, LeagueDuesType
from app.models.team import Team
from app.models.team_golfer_link import TeamRole
from app.models.user import User
from tests.conftest import set_signup_window
from tests.league_fixture import League


def flight_team(session: Session, league: League, name: str = "Late Team") -> dict:
    session.add(LeagueDues(year=2024, type=LeagueDuesType.FLIGHT_DUES, amount=40.0))
    captain = Golfer(name="Late Captain", affiliation=GolferAffiliation.APL_EMPLOYEE)
    session.add(captain)
    session.commit()
    return {
        "flight_id": league.flight_id,
        "name": name,
        "golfer_data": [
            {
                "golfer_id": captain.id,
                "golfer_name": captain.name,
                "role": TeamRole.CAPTAIN,
                "division_id": league.flight_division_id,
            }
        ],
    }


def close_flight_signup(session: Session, league: League) -> None:
    set_signup_window(session, session.get(Flight, league.flight_id), open_now=False)


def team_names(session: Session) -> set[str]:
    session.rollback()
    return set(session.exec(select(Team.name)).all())


def test_signup_closed_for_anyone(
    league: League, session: Session, client_unauthorized: TestClient
):
    close_flight_signup(session, league)
    response = client_unauthorized.post("/teams/", json=flight_team(session, league))
    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert response.json() == {
        "detail": "Sign-up for flight 'Test Flight (2024)' is closed"
    }
    assert "Late Team" not in team_names(session)


def test_signup_open_for_anyone(
    league: League, session: Session, client_unauthorized: TestClient
):
    set_signup_window(session, session.get(Flight, league.flight_id), open_now=True)
    response = client_unauthorized.post("/teams/", json=flight_team(session, league))
    assert response.status_code == status.HTTP_201_CREATED
    assert "Late Team" in team_names(session)


def test_signup_closed_flight_editor(league: League, session: Session, client_as):
    close_flight_signup(session, league)
    client = client_as(
        User(username="fe", is_admin=False, edit_flights=True, disabled=False)
    )
    response = client.post("/teams/", json=flight_team(session, league))
    assert response.status_code == status.HTTP_201_CREATED
    assert "Late Team" in team_names(session)


def test_signup_closed_tournament_editor(league: League, session: Session, client_as):
    close_flight_signup(session, league)
    client = client_as(
        User(username="te", is_admin=False, edit_tournaments=True, disabled=False)
    )
    response = client.post("/teams/", json=flight_team(session, league))
    assert response.status_code == status.HTTP_403_FORBIDDEN


def test_update_team_closed_for_anyone(
    league: League, session: Session, client_unauthorized: TestClient
):
    close_flight_signup(session, league)
    response = client_unauthorized.put(
        f"/teams/{league.home_team_id}",
        json=flight_team(session, league, name="Renamed"),
    )
    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert "Renamed" not in team_names(session)


def test_update_team_closed_admin(
    league: League, session: Session, client_admin: TestClient
):
    close_flight_signup(session, league)
    payload = flight_team(session, league, name="Renamed")
    response = client_admin.put(f"/teams/{league.home_team_id}", json=payload)
    assert response.status_code == status.HTTP_200_OK
    assert "Renamed" in team_names(session)
