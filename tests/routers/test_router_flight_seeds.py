"""Playoff flights and their seeds (#486)."""

import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.models.flight import Flight
from app.models.flight_team_link import FlightTeamLink
from app.models.user import User
from tests.league_fixture import League


@pytest.fixture()
def playoff(league: League, session: Session) -> League:
    """The league, with its flight marked as a playoff flight."""
    session.get(Flight, league.flight_id).is_playoff = True
    session.commit()
    return league


def put_seeds(client: TestClient, flight_id: int, seeds: list[tuple[int, int]]):
    return client.put(
        f"/flights/seeds/{flight_id}",
        json=[{"team_id": team_id, "seed": seed} for team_id, seed in seeds],
    )


def stored_seeds(session: Session, flight_id: int) -> dict[int, int | None]:
    session.rollback()  # committed changes survive a rollback
    session.expire_all()
    links = session.exec(
        select(FlightTeamLink).where(FlightTeamLink.flight_id == flight_id)
    ).all()
    return {link.team_id: link.seed for link in links}


# --- Reading -------------------------------------------------------------------


def test_flights_without_seeds_read_as_before(
    league: League, client_unauthorized: TestClient
):
    teams = client_unauthorized.get(f"/flights/teams/{league.flight_id}").json()
    assert [team["seed"] for team in teams] == [None, None]
    assert (
        client_unauthorized.get(f"/flights/info/{league.flight_id}").json()[
            "is_playoff"
        ]
        is False
    )
    assert (
        client_unauthorized.get(f"/flights/{league.flight_id}").json()["is_playoff"]
        is False
    )


def test_seeds_are_returned_with_the_flights_teams(
    playoff: League, client_admin: TestClient, client_unauthorized: TestClient
):
    put_seeds(
        client_admin,
        playoff.flight_id,
        [(playoff.home_team_id, 2), (playoff.away_team_id, 1)],
    )

    teams = client_unauthorized.get(f"/flights/teams/{playoff.flight_id}").json()
    assert {team["team_id"]: team["seed"] for team in teams} == {
        playoff.home_team_id: 2,
        playoff.away_team_id: 1,
    }
    flight = client_unauthorized.get(f"/flights/{playoff.flight_id}").json()
    assert flight["is_playoff"] is True
    assert {team["id"]: team["seed"] for team in flight["teams"]} == {
        playoff.home_team_id: 2,
        playoff.away_team_id: 1,
    }
    assert (
        client_unauthorized.get(f"/flights/info/{playoff.flight_id}").json()[
            "is_playoff"
        ]
        is True
    )


def test_update_flight_marks_a_playoff_flight(
    league: League, session: Session, client_admin: TestClient
):
    flight = client_admin.get(f"/flights/{league.flight_id}").json()
    response = client_admin.put(
        f"/flights/{league.flight_id}",
        json={
            "id": league.flight_id,
            "name": flight["name"],
            "year": flight["year"],
            "secretary": flight["secretary"],
            "signup_start_date": flight["signup_start_date"],
            "signup_stop_date": flight["signup_stop_date"],
            "start_date": flight["start_date"],
            "weeks": flight["weeks"],
            "is_playoff": True,
        },
    )

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["is_playoff"] is True
    session.expire_all()
    assert session.get(Flight, league.flight_id).is_playoff is True


# --- Setting -------------------------------------------------------------------


def test_set_seeds(playoff: League, session: Session, client_admin: TestClient):
    response = put_seeds(
        client_admin,
        playoff.flight_id,
        [(playoff.home_team_id, 1), (playoff.away_team_id, 2)],
    )

    assert response.status_code == status.HTTP_200_OK
    assert {team["team_id"]: team["seed"] for team in response.json()} == {
        playoff.home_team_id: 1,
        playoff.away_team_id: 2,
    }
    assert stored_seeds(session, playoff.flight_id) == {
        playoff.home_team_id: 1,
        playoff.away_team_id: 2,
    }


def test_two_teams_can_swap_seeds(
    playoff: League, session: Session, client_admin: TestClient
):
    put_seeds(
        client_admin,
        playoff.flight_id,
        [(playoff.home_team_id, 1), (playoff.away_team_id, 2)],
    )

    response = put_seeds(
        client_admin,
        playoff.flight_id,
        [(playoff.home_team_id, 2), (playoff.away_team_id, 1)],
    )

    assert response.status_code == status.HTTP_200_OK
    assert stored_seeds(session, playoff.flight_id) == {
        playoff.home_team_id: 2,
        playoff.away_team_id: 1,
    }


def test_a_team_left_out_loses_its_seed(
    playoff: League, session: Session, client_admin: TestClient
):
    put_seeds(
        client_admin,
        playoff.flight_id,
        [(playoff.home_team_id, 1), (playoff.away_team_id, 2)],
    )

    response = put_seeds(client_admin, playoff.flight_id, [(playoff.away_team_id, 1)])

    assert response.status_code == status.HTTP_200_OK
    assert stored_seeds(session, playoff.flight_id) == {
        playoff.home_team_id: None,
        playoff.away_team_id: 1,
    }


def test_flight_editors_can_set_seeds(playoff: League, client_as):
    client = client_as(
        User(username="editor", is_admin=False, edit_flights=True, disabled=False)
    )
    response = put_seeds(client, playoff.flight_id, [(playoff.home_team_id, 1)])
    assert response.status_code == status.HTTP_200_OK


def test_other_users_cannot_set_seeds(
    playoff: League, session: Session, client_non_admin: TestClient
):
    response = put_seeds(
        client_non_admin, playoff.flight_id, [(playoff.home_team_id, 1)]
    )
    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert stored_seeds(session, playoff.flight_id)[playoff.home_team_id] is None


def test_set_seeds_flight_not_found(client_admin: TestClient):
    response = put_seeds(client_admin, 99999, [])
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json()["detail"] == "Flight not found"


@pytest.mark.parametrize(
    ("seeds", "detail"),
    [
        (
            lambda lg: [(lg.home_team_id, 1), (lg.away_team_id, 1)],
            "Two teams can't share a seed",
        ),
        (
            lambda lg: [(lg.home_team_id, 1), (lg.home_team_id, 2)],
            "A team can only have one seed",
        ),
        (lambda lg: [(lg.tournament_team_id, 1)], None),
    ],
    ids=["shared seed", "team twice", "team outside the flight"],
)
def test_set_seeds_rejects_and_saves_nothing(
    playoff: League, session: Session, client_admin: TestClient, seeds, detail
):
    put_seeds(client_admin, playoff.flight_id, [(playoff.home_team_id, 3)])

    response = put_seeds(client_admin, playoff.flight_id, seeds(playoff))

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json()["detail"] == (
        detail or f"Team id={playoff.tournament_team_id} isn't in this flight"
    )
    assert stored_seeds(session, playoff.flight_id) == {
        playoff.home_team_id: 3,
        playoff.away_team_id: None,
    }


def test_regular_flights_have_no_seeds(league: League, client_admin: TestClient):
    response = put_seeds(client_admin, league.flight_id, [(league.home_team_id, 1)])
    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json()["detail"] == "Only playoff flights have seeds"


def test_seeds_start_at_one(playoff: League, client_admin: TestClient):
    response = put_seeds(client_admin, playoff.flight_id, [(playoff.home_team_id, 0)])
    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


# --- The database keeps seeds unique ----------------------------------------------


def test_database_rejects_a_shared_seed(league: League, session: Session):
    links = session.exec(
        select(FlightTeamLink).where(FlightTeamLink.flight_id == league.flight_id)
    ).all()
    for link in links:
        link.seed = 1
    with pytest.raises(IntegrityError):
        session.flush()
