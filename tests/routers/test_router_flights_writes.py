"""Write paths of the flights router: update, delete and moving teams."""

from datetime import datetime, timezone

import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.models.division import Division
from app.models.flight import Flight
from app.models.flight_division_link import FlightDivisionLink
from app.models.flight_team_link import FlightTeamLink
from app.models.golfer import Golfer, GolferAffiliation
from app.models.team import Team
from app.models.team_golfer_link import TeamGolferLink, TeamRole
from app.models.tee import TeeGender
from app.models.user import User
from tests.league_fixture import League


def flight_payload(**overrides) -> dict:
    payload = {
        "name": "Flight",
        "year": 2024,
        "course_id": 1,
        "secretary": "Sec",
        "signup_start_date": "2024-01-01T00:00:00Z",
        "signup_stop_date": "2024-01-15T00:00:00Z",
        "start_date": "2024-04-01T00:00:00Z",
        "weeks": 10,
    }
    payload.update(overrides)
    return payload


# --- Update and delete ---------------------------------------------------------


def test_update_flight(league: League, session: Session, client_admin: TestClient):
    response = client_admin.put(
        f"/flights/{league.flight_id}",
        json=flight_payload(
            id=league.flight_id, course_id=league.course_id, name="Renamed", weeks=12
        ),
    )
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["name"] == "Renamed"

    session.rollback()  # committed changes survive a rollback
    session.expire_all()
    assert session.get(Flight, league.flight_id).weeks == 12


def test_update_flight_not_found(client_admin: TestClient):
    response = client_admin.put("/flights/99999", json=flight_payload(id=99999))
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json()["detail"] == "Flight not found"


def test_update_flight_missing_division(league: League, client_admin: TestClient):
    response = client_admin.put(
        f"/flights/{league.flight_id}",
        json=flight_payload(
            id=league.flight_id,
            course_id=league.course_id,
            divisions=[
                {
                    "id": 99999,
                    "name": "Ghost",
                    "gender": "MENS",
                    "primary_tee_id": league.mens_tee_id,
                    "secondary_tee_id": league.ladies_tee_id,
                }
            ],
        ),
    )
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json()["detail"] == "Division (id=99999) not found"


def test_update_flight_edit_flights_permission(
    league: League, client_non_admin: TestClient
):
    response = client_non_admin.put(
        f"/flights/{league.flight_id}", json=flight_payload(id=league.flight_id)
    )
    assert response.status_code == status.HTTP_403_FORBIDDEN


def test_delete_flight_not_found(client_admin: TestClient):
    response = client_admin.delete("/flights/99999")
    assert response.status_code == status.HTTP_404_NOT_FOUND


def test_delete_flight_is_committed(
    league: League, session: Session, client_admin: TestClient
):
    response = client_admin.delete(f"/flights/{league.other_flight_id}")
    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert response.content == b""
    session.rollback()
    assert session.get(Flight, league.other_flight_id) is None


# --- Moving a team between flights ---------------------------------------------


@pytest.fixture()
def movable(league: League, session: Session) -> dict:
    """A 2024 flight with a "Middle" division, and a team without matches."""
    target_flight = Flight(
        name="Target Flight",
        year=2024,
        secretary="Sec",
        signup_start_date=datetime(2024, 3, 1, tzinfo=timezone.utc),
        signup_stop_date=datetime(2024, 4, 1, tzinfo=timezone.utc),
        start_date=datetime(2024, 5, 1, tzinfo=timezone.utc),
        weeks=10,
    )
    target_division = Division(
        name="Middle",
        gender=TeeGender.MENS,
        primary_tee_id=league.mens_tee_id,
        secondary_tee_id=league.ladies_tee_id,
    )
    team = Team(name="Free Agents FC")
    golfers = [
        Golfer(name="Mover One", affiliation=GolferAffiliation.APL_EMPLOYEE),
        Golfer(name="Mover Two", affiliation=GolferAffiliation.APL_EMPLOYEE),
    ]
    session.add_all([target_flight, target_division, team, *golfers])
    session.flush()
    session.add_all(
        [
            FlightDivisionLink(
                flight_id=target_flight.id, division_id=target_division.id
            ),
            FlightTeamLink(flight_id=league.flight_id, team_id=team.id),
            TeamGolferLink(
                team_id=team.id,
                golfer_id=golfers[0].id,
                division_id=league.flight_division_id,
                role=TeamRole.CAPTAIN,
            ),
            TeamGolferLink(
                team_id=team.id,
                golfer_id=golfers[1].id,
                division_id=league.flight_division_id,
                role=TeamRole.PLAYER,
            ),
        ]
    )
    session.commit()
    return {
        "team_id": team.id,
        "flight_id": target_flight.id,
        "division_id": target_division.id,
        "golfer_ids": [g.id for g in golfers],
    }


def move(client: TestClient, team_id: int, flight_id: int):
    return client.patch(
        "/flights/move-team", json={"team_id": team_id, "flight_id": flight_id}
    )


def test_move_team(movable: dict, session: Session, client_admin: TestClient):
    response = move(client_admin, movable["team_id"], movable["flight_id"])
    assert response.status_code == status.HTTP_200_OK

    session.rollback()  # committed changes survive a rollback
    session.expire_all()
    link = session.exec(
        select(FlightTeamLink).where(FlightTeamLink.team_id == movable["team_id"])
    ).one()
    assert link.flight_id == movable["flight_id"]

    golfer_links = session.exec(
        select(TeamGolferLink).where(TeamGolferLink.team_id == movable["team_id"])
    ).all()
    # Golfers keep their roles and move to the same-named division
    assert {(g.golfer_id, g.role, g.division_id) for g in golfer_links} == {
        (movable["golfer_ids"][0], TeamRole.CAPTAIN, movable["division_id"]),
        (movable["golfer_ids"][1], TeamRole.PLAYER, movable["division_id"]),
    }


def test_move_team_drops_its_seed(
    movable: dict, session: Session, client_admin: TestClient
):
    """A seed is a team's place in one flight (#486), so it doesn't move."""
    link = session.exec(
        select(FlightTeamLink).where(FlightTeamLink.team_id == movable["team_id"])
    ).one()
    link.seed = 1
    session.commit()

    response = move(client_admin, movable["team_id"], movable["flight_id"])

    assert response.status_code == status.HTTP_200_OK
    session.rollback()
    session.expire_all()
    link = session.exec(
        select(FlightTeamLink).where(FlightTeamLink.team_id == movable["team_id"])
    ).one()
    assert (link.flight_id, link.seed) == (movable["flight_id"], None)


def test_move_team_unauthorized(movable: dict, client_non_admin: TestClient):
    response = move(client_non_admin, movable["team_id"], movable["flight_id"])
    assert response.status_code == status.HTTP_403_FORBIDDEN


def test_move_team_not_found(movable: dict, client_admin: TestClient):
    response = move(client_admin, 99999, movable["flight_id"])
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json()["detail"] == "Team not found"


def test_move_team_with_matches(league: League, movable: dict, client_admin):
    response = move(client_admin, league.home_team_id, movable["flight_id"])
    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json()["detail"] == "Cannot move team with allocated matches"


def test_move_team_same_flight(league: League, movable: dict, client_admin):
    response = move(client_admin, movable["team_id"], league.flight_id)
    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json()["detail"] == "Team is already on requested flight"


def test_move_team_flight_not_found(movable: dict, client_admin: TestClient):
    response = move(client_admin, movable["team_id"], 99999)
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json()["detail"] == "New flight not found"


def test_move_team_different_year(league: League, movable: dict, client_admin):
    response = move(client_admin, movable["team_id"], league.other_flight_id)
    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert (
        response.json()["detail"]
        == "Cannot move team between flights from different years"
    )


def test_move_team_missing_division(
    movable: dict, session: Session, client_admin: TestClient
):
    division = session.get(Division, movable["division_id"])
    division.name = "Renamed"
    session.add(division)
    session.commit()

    response = move(client_admin, movable["team_id"], movable["flight_id"])
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json()["detail"] == (
        f"Unable to find division with name=Middle in flight id={movable['flight_id']}"
    )


def test_update_flight_saves_nothing_when_division_missing(
    league: League, session: Session, client_admin: TestClient
):
    response = client_admin.put(
        f"/flights/{league.flight_id}",
        json=flight_payload(
            id=league.flight_id,
            course_id=league.course_id,
            name="Should not be saved",
            divisions=[
                {
                    "id": 99999,
                    "name": "Ghost",
                    "gender": "MENS",
                    "primary_tee_id": league.mens_tee_id,
                    "secondary_tee_id": league.ladies_tee_id,
                }
            ],
        ),
    )
    assert response.status_code == status.HTTP_404_NOT_FOUND

    session.rollback()
    session.expire_all()
    assert session.get(Flight, league.flight_id).name == "Test Flight"


# --- Ids come from the URL, never the body (#407) --------------------------------


def flight_names(session: Session) -> list[str]:
    session.expire_all()
    return sorted(f.name for f in session.exec(select(Flight)))


def test_create_flight_with_id(league: League, session: Session, client_admin):
    """A create used to update the flight the id named."""
    before = flight_names(session)

    response = client_admin.post(
        "/flights/",
        json=flight_payload(id=league.other_flight_id, course_id=league.course_id),
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json() == {"detail": "A new flight can't have an id"}
    assert flight_names(session) == before


def test_create_flight_with_division_id(league: League, session: Session, client_admin):
    """A create used to update the division the id named."""
    response = client_admin.post(
        "/flights/",
        json=flight_payload(
            course_id=league.course_id,
            divisions=[
                {
                    "id": league.flight_division_id,
                    "name": "Taken",
                    "gender": "MENS",
                    "primary_tee_id": league.mens_tee_id,
                    "secondary_tee_id": league.ladies_tee_id,
                }
            ],
        ),
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json() == {"detail": "A new flight's divisions can't have ids"}
    session.expire_all()
    assert session.get(Division, league.flight_division_id).name != "Taken"


def test_update_flight_with_another_flights_id(
    league: League, session: Session, client_admin
):
    """The update used to change the flight named in the body."""
    before = flight_names(session)

    response = client_admin.put(
        f"/flights/{league.flight_id}",
        json=flight_payload(id=league.other_flight_id, course_id=league.course_id),
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json() == {"detail": "Flight id doesn't match the URL"}
    assert flight_names(session) == before


def test_update_flight_without_body_id(league: League, session: Session, client_as):
    """The update used to create a new flight, even for flight editors, who
    can't create flights."""
    client = client_as(
        User(username="editor", is_admin=False, edit_flights=True, disabled=False)
    )
    count = len(flight_names(session))

    response = client.put(
        f"/flights/{league.flight_id}",
        json=flight_payload(course_id=league.course_id, name="Renamed"),
    )

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["id"] == league.flight_id
    assert len(flight_names(session)) == count
    assert session.get(Flight, league.flight_id).name == "Renamed"


# --- Division ids must belong to the flight in the URL (#413) --------------------


def division_payload(league: League, division_id: int) -> dict:
    return {
        "id": division_id,
        "name": "Renamed",
        "gender": "MENS",
        "primary_tee_id": league.mens_tee_id,
        "secondary_tee_id": league.ladies_tee_id,
    }


@pytest.mark.parametrize("owner", ["other flight", "tournament"])
def test_update_flight_with_another_owners_division(
    league: League, session: Session, client_as, owner: str
):
    """The update used to change the named division and link it to this flight.
    A flight editor could change any flight's or tournament's division."""
    if owner == "tournament":
        division_id = league.tournament_division_id
    else:
        division = Division(
            name="Other", gender=TeeGender.MENS, primary_tee_id=league.mens_tee_id
        )
        session.add(division)
        session.flush()
        session.add(
            FlightDivisionLink(
                flight_id=league.other_flight_id, division_id=division.id
            )
        )
        session.commit()
        division_id = division.id
    name_before = session.get(Division, division_id).name
    client = client_as(
        User(username="editor", is_admin=False, edit_flights=True, disabled=False)
    )

    response = client.put(
        f"/flights/{league.flight_id}",
        json=flight_payload(
            course_id=league.course_id,
            name="Not saved",
            divisions=[division_payload(league, division_id)],
        ),
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json() == {
        "detail": f"Division (id={division_id}) belongs to another flight"
    }
    session.rollback()
    session.expire_all()
    assert session.get(Division, division_id).name == name_before
    assert session.get(Flight, league.flight_id).name == "Test Flight"
    assert session.get(FlightDivisionLink, (league.flight_id, division_id)) is None


def test_update_flight_with_own_division(
    league: League, session: Session, client_admin
):
    response = client_admin.put(
        f"/flights/{league.flight_id}",
        json=flight_payload(
            course_id=league.course_id,
            divisions=[division_payload(league, league.flight_division_id)],
        ),
    )

    assert response.status_code == status.HTTP_200_OK
    session.rollback()
    session.expire_all()
    assert session.get(Division, league.flight_division_id).name == "Renamed"
