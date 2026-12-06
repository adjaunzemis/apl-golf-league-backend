from datetime import datetime, timedelta, timezone

import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.models.division import Division
from app.models.flight import Flight
from app.models.flight_division_link import FlightDivisionLink
from app.models.flight_team_link import FlightTeamLink
from app.models.golfer import Golfer
from app.models.payment import LeagueDues, LeagueDuesType
from app.models.team import Team
from app.models.team_golfer_link import TeamGolferLink, TeamRole
from app.models.tee import TeeGender


def test_create_team_without_flight_or_tournament(client_unauthorized: TestClient):
    response = client_unauthorized.post(
        "/teams/", json={"name": "Test Team Name", "golfer_data": []}
    )
    assert response.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.parametrize(
    "name, flight_id, golfer_data",
    [
        (
            "Test Team Name",
            1,
            [
                {
                    "golfer_id": 1,
                    "golfer_name": "Test Golfer",
                    "division_id": 1,
                    "role": TeamRole.CAPTAIN,
                }
            ],
        )
    ],
)
def test_create_team_flight(
    session: Session,
    client_unauthorized: TestClient,
    name: str,
    flight_id: int,
    golfer_data: list,
):
    # Sign up the golfers created here, whatever ids they get
    golfer_data = [dict(g) for g in golfer_data]
    for g in golfer_data:
        golfer = Golfer(name=g["golfer_name"])
        session.add(golfer)
        session.flush()
        g["golfer_id"] = golfer.id

    session.add(
        Flight(
            name="Test Flight",
            year=2021,
            id=flight_id,
            secretary="Test Secretary",
            # Sign-up is open, so anyone may sign up (#378)
            signup_start_date=datetime.now(timezone.utc) - timedelta(days=1),
            signup_stop_date=datetime.now(timezone.utc) + timedelta(days=1),
            start_date=datetime(2021, 4, 1, tzinfo=timezone.utc),
            weeks=18,
        )
    )
    session.add(LeagueDues(year=2021, type=LeagueDuesType.FLIGHT_DUES, amount=50))

    session.add(Division(name="Test Division", gender=TeeGender.MENS, id=1))
    session.commit()

    response = client_unauthorized.post(
        "/teams/",
        json={"name": name, "flight_id": flight_id, "golfer_data": golfer_data},
    )
    assert response.status_code == status.HTTP_201_CREATED

    data = response.json()
    assert data["name"] == name
    assert data["id"] is not None


@pytest.mark.parametrize(
    "name, flight_id, golfer_data", [(None, 1, []), ("Test Team Name", 1, None)]
)
def test_create_team_flight_incomplete(
    client_unauthorized: TestClient, name: str, flight_id: int, golfer_data: list
):
    response = client_unauthorized.post(
        "/teams/",
        json={"name": name, "flight_id": flight_id, "golfer_data": golfer_data},
    )
    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


@pytest.mark.parametrize(
    "name, flight_id, golfer_data",
    [
        ({"key": "value"}, 1, []),
        ("Test Team Name", {"key": "value"}, []),
        ("Test Team Name", 1, {"key": "value"}),
    ],
)
def test_create_team_flight_invalid(
    client_unauthorized: TestClient, name: str, flight_id: int, golfer_data: list
):
    response = client_unauthorized.post(
        "/teams/",
        json={"name": name, "flight_id": flight_id, "golfer_data": golfer_data},
    )
    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


def test_read_teams(session: Session, client_unauthorized: TestClient):
    session.add(Division(name="Test Division", gender=TeeGender.MENS, id=1))
    golfers = [
        Golfer(name="Test Golfer 1", id=1),
        Golfer(name="Test Golfer 2", id=2),
        Golfer(name="Test Golfer 3", id=3),
    ]
    for golfer in golfers:
        session.add(golfer)

    session.add(
        Flight(
            name="Test Flight",
            year=2021,
            id=1,
            secretary="Test Secretary",
            signup_start_date=datetime(2021, 3, 1, tzinfo=timezone.utc),
            signup_stop_date=datetime(2021, 3, 15, tzinfo=timezone.utc),
            start_date=datetime(2021, 4, 1, tzinfo=timezone.utc),
            weeks=18,
        )
    )

    teams = [
        Team(name="Test Team 1", flight_id=1, id=1),
        Team(name="Test Team 2", flight_id=1, id=2),
    ]
    for team in teams:
        session.add(team)

    session.flush()  # parents must exist before links
    session.add(
        TeamGolferLink(team_id=1, golfer_id=1, division_id=1, role=TeamRole.CAPTAIN)
    )
    session.add(
        TeamGolferLink(team_id=2, golfer_id=2, division_id=1, role=TeamRole.CAPTAIN)
    )
    session.add(
        TeamGolferLink(team_id=2, golfer_id=3, division_id=1, role=TeamRole.PLAYER)
    )

    session.commit()

    response = client_unauthorized.get("/teams/")
    assert response.status_code == status.HTTP_200_OK

    data = response.json()
    assert len(data) == len(teams)
    for dIdx in range(len(data)):
        assert data[dIdx]["name"] == teams[dIdx].name
        assert data[dIdx]["id"] == teams[dIdx].id


def test_read_team_flight(session: Session, client_unauthorized: TestClient):
    golfers = [
        Golfer(name="Test Golfer 1", id=1),
        Golfer(name="Test Golfer 2", id=2),
        Golfer(name="Test Golfer 3", id=3),
    ]
    for golfer in golfers:
        session.add(golfer)

    session.add(
        Flight(
            name="Test Flight",
            year=2021,
            id=1,
            secretary="Test Secretary",
            signup_start_date=datetime(2021, 3, 1, tzinfo=timezone.utc),
            signup_stop_date=datetime(2021, 3, 15, tzinfo=timezone.utc),
            start_date=datetime(2021, 4, 1, tzinfo=timezone.utc),
            weeks=18,
        )
    )
    session.add(Division(name="Test Division", gender=TeeGender.MENS, id=1))
    session.flush()  # the division must exist before it's linked
    session.add(FlightDivisionLink(flight_id=1, division_id=1))

    team = Team(name="Test Team 1", flight_id=1, id=1)
    session.add(team)

    session.flush()  # parents must exist before links
    session.add(FlightTeamLink(flight_id=1, team_id=1))

    session.add(
        TeamGolferLink(team_id=1, golfer_id=1, division_id=1, role=TeamRole.CAPTAIN)
    )
    session.add(
        TeamGolferLink(team_id=1, golfer_id=2, division_id=1, role=TeamRole.PLAYER)
    )
    session.add(
        TeamGolferLink(team_id=1, golfer_id=3, division_id=1, role=TeamRole.SUBSTITUTE)
    )

    session.commit()

    response = client_unauthorized.get(f"/teams/{team.id}")
    assert response.status_code == status.HTTP_200_OK

    data = response.json()
    assert data["name"] == team.name
    assert data["id"] == team.id


def test_delete_team(session: Session, client_admin: TestClient):
    team = Team(name="Test Team 1", flight_id=1)
    session.add(team)
    session.commit()

    response = client_admin.delete(f"/teams/{team.id}")
    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert response.content == b""

    team_db = session.get(Team, team.id)
    assert team_db is None


def test_delete_team_unauthorized(session: Session, client_unauthorized: TestClient):
    team = Team(name="Test Team 1", flight_id=1)
    session.add(team)
    session.commit()

    response = client_unauthorized.delete(f"/teams/{team.id}")
    assert response.status_code == status.HTTP_401_UNAUTHORIZED
