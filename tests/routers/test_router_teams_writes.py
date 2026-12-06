"""Team sign-ups: create, update and delete teams with their golfers and fees."""

import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlalchemy.exc import NoResultFound
from sqlmodel import Session, select

from app.models.flight import Flight
from app.models.flight_team_link import FlightTeamLink
from app.models.golfer import Golfer, GolferAffiliation
from app.models.payment import (
    LeagueDues,
    LeagueDuesPayment,
    LeagueDuesType,
    TournamentEntryFeePayment,
    TournamentEntryFeeType,
)
from app.models.team import Team
from app.models.team_golfer_link import TeamGolferLink, TeamRole
from app.models.tournament import Tournament
from app.models.tournament_team_link import TournamentTeamLink
from tests.league_fixture import League

# These tests cover the other sign-up rules; the window has its own tests
pytestmark = pytest.mark.usefixtures("open_signup")


@pytest.fixture()
def signup(league: League, session: Session) -> dict:
    """League plus flight dues, tournament fees and two unassigned golfers."""
    session.add(LeagueDues(year=2024, type=LeagueDuesType.FLIGHT_DUES, amount=40.0))
    tournament = session.get(Tournament, league.tournament_id)
    tournament.members_entry_fee = 50.0
    tournament.non_members_entry_fee = 60.0
    session.add(tournament)
    new_golfers = [
        Golfer(name="New One", affiliation=GolferAffiliation.APL_EMPLOYEE),
        Golfer(name="New Two", affiliation=GolferAffiliation.APL_EMPLOYEE),
    ]
    session.add_all(new_golfers)
    session.commit()
    return {"league": league, "golfer_ids": [g.id for g in new_golfers]}


def golfer(golfer_id: int, role: TeamRole, division_id: int, name: str = "Golfer"):
    return {
        "golfer_id": golfer_id,
        "golfer_name": name,
        "role": role,
        "division_id": division_id,
    }


def flight_team(signup: dict, name: str = "New Team", golfers=None) -> dict:
    league: League = signup["league"]
    one, two = signup["golfer_ids"]
    if golfers is None:
        golfers = [
            golfer(one, TeamRole.CAPTAIN, league.flight_division_id),
            golfer(two, TeamRole.SUBSTITUTE, league.flight_division_id),
        ]
    return {"flight_id": league.flight_id, "name": name, "golfer_data": golfers}


def tournament_team(signup: dict, name: str = "New Team", golfers=None) -> dict:
    league: League = signup["league"]
    one, two = signup["golfer_ids"]
    if golfers is None:
        golfers = [
            golfer(one, TeamRole.CAPTAIN, league.tournament_division_id),
            golfer(two, TeamRole.PLAYER, league.tournament_division_id),
        ]
    return {"tournament_id": league.tournament_id, "name": name, "golfer_data": golfers}


def dues(session: Session, golfer_id: int) -> list[LeagueDuesPayment]:
    return session.exec(
        select(LeagueDuesPayment).where(LeagueDuesPayment.golfer_id == golfer_id)
    ).all()


def fees(session: Session, golfer_id: int) -> list[TournamentEntryFeePayment]:
    return session.exec(
        select(TournamentEntryFeePayment).where(
            TournamentEntryFeePayment.golfer_id == golfer_id
        )
    ).all()


def team_golfers(session: Session, team_id: int) -> dict[int, TeamGolferLink]:
    return {
        link.golfer_id: link
        for link in session.exec(
            select(TeamGolferLink).where(TeamGolferLink.team_id == team_id)
        ).all()
    }


# --- Reading -------------------------------------------------------------------


def test_read_teams_paginated(league: League, client_unauthorized: TestClient):
    response = client_unauthorized.get("/teams/", params={"offset": 1, "limit": 1})
    assert response.status_code == status.HTTP_200_OK
    assert [t["id"] for t in response.json()] == [league.away_team_id]


def test_read_team_not_found(client_unauthorized: TestClient):
    assert client_unauthorized.get("/teams/99999").status_code == 404


def test_read_team_not_on_flight(league: League, client_unauthorized: TestClient):
    response = client_unauthorized.get(f"/teams/{league.tournament_team_id}")
    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json()["detail"] == "Team 'Tee Party' is not on a flight"


# --- Creating flight teams -----------------------------------------------------


def test_create_flight_team(signup: dict, session: Session, client_unauthorized):
    league: League = signup["league"]
    captain, substitute = signup["golfer_ids"]
    response = client_unauthorized.post("/teams/", json=flight_team(signup))
    assert response.status_code == status.HTTP_201_CREATED
    team_id = response.json()["id"]

    session.rollback()  # committed changes survive a rollback
    link = session.exec(
        select(FlightTeamLink).where(FlightTeamLink.team_id == team_id)
    ).one()
    assert link.flight_id == league.flight_id
    assert {g: link.role for g, link in team_golfers(session, team_id).items()} == {
        captain: TeamRole.CAPTAIN,
        substitute: TeamRole.SUBSTITUTE,
    }
    # Dues are created for team members, but not substitutes
    (captain_dues,) = dues(session, captain)
    assert (captain_dues.year, captain_dues.amount_due) == (2024, 40.0)
    assert dues(session, substitute) == []


def test_create_flight_team_keeps_existing_dues(
    signup: dict, session: Session, client_unauthorized
):
    captain = signup["golfer_ids"][0]
    session.add(
        LeagueDuesPayment(
            golfer_id=captain,
            year=2024,
            type=LeagueDuesType.FLIGHT_DUES,
            amount_due=40.0,
            amount_paid=40.0,
        )
    )
    session.commit()

    response = client_unauthorized.post("/teams/", json=flight_team(signup))
    assert response.status_code == status.HTTP_201_CREATED
    assert [d.amount_paid for d in dues(session, captain)] == [40.0]


def test_create_team_with_flight_and_tournament(signup: dict, client_unauthorized):
    payload = flight_team(signup)
    payload["tournament_id"] = signup["league"].tournament_id
    response = client_unauthorized.post("/teams/", json=payload)
    assert response.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.parametrize(
    "name, detail",
    [
        ("Home Team", "Team 'Home Team' already exists in this flight"),
        ("AB", "Invalid team name, too short (min: 3 characters)"),
        ("A" * 33, "Invalid team name, too long (max: 32 characters)"),
        ("Bad*Name", "Invalid team name, alphanumeric characters only"),
    ],
)
def test_create_flight_team_invalid_name(
    signup: dict, client_unauthorized, name: str, detail: str
):
    response = client_unauthorized.post("/teams/", json=flight_team(signup, name=name))
    assert response.status_code in (400, 409)
    assert response.json()["detail"] == detail


def test_create_flight_team_golfer_rules(signup: dict, client_unauthorized):
    league: League = signup["league"]
    one, two = signup["golfer_ids"]
    division = league.flight_division_id

    def post(golfers):
        response = client_unauthorized.post(
            "/teams/", json=flight_team(signup, golfers=golfers)
        )
        assert response.status_code == status.HTTP_409_CONFLICT
        return response.json()["detail"]

    assert post(
        [
            golfer(one, TeamRole.CAPTAIN, division),
            golfer(one, TeamRole.PLAYER, division),
        ]
    ) == ("Team 'New Team' contains duplicate golfer sign-ups")
    assert post(
        [
            golfer(one, TeamRole.CAPTAIN, division),
            golfer(league.away_golfer_id, TeamRole.PLAYER, division, "Away Golfer"),
        ]
    ) == ("Golfer 'Away Golfer' is already on a team")
    assert post(
        [
            golfer(one, TeamRole.CAPTAIN, division),
            golfer(two, TeamRole.CAPTAIN, division),
        ]
    ) == ("Team 'New Team' cannot have more than one captain")
    assert post([golfer(one, TeamRole.PLAYER, division)]) == (
        "Team 'New Team' must have a captain"
    )


# --- Creating tournament teams -------------------------------------------------


def test_create_tournament_team(signup: dict, session: Session, client_unauthorized):
    league: League = signup["league"]
    member, non_member = signup["golfer_ids"]
    session.add(
        LeagueDuesPayment(
            golfer_id=member,
            year=2024,
            type=LeagueDuesType.FLIGHT_DUES,
            amount_due=40.0,
        )
    )
    session.commit()

    response = client_unauthorized.post("/teams/", json=tournament_team(signup))
    assert response.status_code == status.HTTP_201_CREATED
    team_id = response.json()["id"]

    session.rollback()
    link = session.exec(
        select(TournamentTeamLink).where(TournamentTeamLink.team_id == team_id)
    ).one()
    assert link.tournament_id == league.tournament_id
    assert set(team_golfers(session, team_id)) == {member, non_member}
    # Golfers with league dues pay the member fee
    (member_fee,) = fees(session, member)
    assert (member_fee.type, member_fee.amount_due) == (
        TournamentEntryFeeType.MEMBER_FEE,
        50.0,
    )
    (non_member_fee,) = fees(session, non_member)
    assert (non_member_fee.type, non_member_fee.amount_due) == (
        TournamentEntryFeeType.NON_MEMBER_FEE,
        60.0,
    )


def test_create_tournament_team_duplicate_name(signup: dict, client_unauthorized):
    response = client_unauthorized.post(
        "/teams/", json=tournament_team(signup, name="Tee Party")
    )
    assert response.status_code == status.HTTP_409_CONFLICT
    assert (
        response.json()["detail"]
        == "Team 'Tee Party' already exists in this tournament"
    )


# --- Updating teams ------------------------------------------------------------


def test_update_team_not_found(signup: dict, client_unauthorized):
    response = client_unauthorized.put("/teams/99999", json=flight_team(signup))
    assert response.status_code == status.HTTP_404_NOT_FOUND


def test_update_flight_team(signup: dict, session: Session, client_unauthorized):
    league: League = signup["league"]
    one, two = signup["golfer_ids"]
    team_id = client_unauthorized.post("/teams/", json=flight_team(signup)).json()["id"]

    # Captain leaves; the substitute becomes captain; the away golfer's old
    # team is unaffected; a new member joins.
    session.add(
        Golfer(id=500, name="Joiner", affiliation=GolferAffiliation.APL_RETIREE)
    )
    session.commit()
    response = client_unauthorized.put(
        f"/teams/{team_id}",
        json=flight_team(
            signup,
            name="Renamed Team",
            golfers=[
                golfer(two, TeamRole.CAPTAIN, league.flight_division_id),
                golfer(500, TeamRole.PLAYER, league.flight_division_id),
            ],
        ),
    )
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["name"] == "Renamed Team"

    session.rollback()
    session.expire_all()
    assert {g: link.role for g, link in team_golfers(session, team_id).items()} == {
        two: TeamRole.CAPTAIN,
        500: TeamRole.PLAYER,
    }
    # The departed captain's unpaid dues are removed; the joiner's are created
    assert dues(session, one) == []
    assert [d.amount_due for d in dues(session, 500)] == [40.0]


def test_update_flight_team_keeps_paid_dues(
    signup: dict, session: Session, client_unauthorized
):
    league: League = signup["league"]
    one, two = signup["golfer_ids"]
    team_id = client_unauthorized.post("/teams/", json=flight_team(signup)).json()["id"]
    (payment,) = dues(session, one)
    payment.amount_paid = 40.0
    session.add(payment)
    session.commit()

    response = client_unauthorized.put(
        f"/teams/{team_id}",
        json=flight_team(
            signup, golfers=[golfer(two, TeamRole.CAPTAIN, league.flight_division_id)]
        ),
    )
    assert response.status_code == status.HTTP_200_OK
    assert [d.amount_paid for d in dues(session, one)] == [40.0]


def test_update_tournament_team_removes_unpaid_fee(
    signup: dict, session: Session, client_unauthorized
):
    league: League = signup["league"]
    one, two = signup["golfer_ids"]
    team_id = client_unauthorized.post("/teams/", json=tournament_team(signup)).json()[
        "id"
    ]

    response = client_unauthorized.put(
        f"/teams/{team_id}",
        json=tournament_team(
            signup,
            golfers=[golfer(one, TeamRole.CAPTAIN, league.tournament_division_id)],
        ),
    )
    assert response.status_code == status.HTTP_200_OK
    session.rollback()
    assert set(team_golfers(session, team_id)) == {one}
    assert fees(session, two) == []
    assert len(fees(session, one)) == 1


# --- Deleting teams ------------------------------------------------------------


def test_delete_flight_team(signup: dict, session: Session, client_admin):
    one, two = signup["golfer_ids"]
    team_id = client_admin.post("/teams/", json=flight_team(signup)).json()["id"]

    response = client_admin.delete(f"/teams/{team_id}")
    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert response.content == b""

    session.rollback()  # committed changes survive a rollback
    assert session.get(Team, team_id) is None
    assert team_golfers(session, team_id) == {}
    assert (
        session.exec(
            select(FlightTeamLink).where(FlightTeamLink.team_id == team_id)
        ).all()
        == []
    )
    assert dues(session, one) == []


def test_delete_tournament_team(signup: dict, session: Session, client_admin):
    one, _ = signup["golfer_ids"]
    team_id = client_admin.post("/teams/", json=tournament_team(signup)).json()["id"]

    response = client_admin.delete(f"/teams/{team_id}")
    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert response.content == b""

    session.rollback()
    assert session.get(Team, team_id) is None
    assert (
        session.exec(
            select(TournamentTeamLink).where(TournamentTeamLink.team_id == team_id)
        ).all()
        == []
    )
    assert fees(session, one) == []


def test_delete_team_not_found(client_admin: TestClient):
    assert client_admin.delete("/teams/99999").status_code == 404


def test_delete_team_non_admin(league: League, client_non_admin: TestClient):
    response = client_non_admin.delete(f"/teams/{league.home_team_id}")
    assert response.status_code == status.HTTP_403_FORBIDDEN


def test_create_flight_team_saves_nothing_on_error(
    signup: dict, session: Session, client_unauthorized
):
    # Without a dues amount for the year, sign-up fails after the team and its
    # flight link were written. They are committed together, so nothing stays.
    session.delete(session.exec(select(LeagueDues)).one())
    session.commit()

    with pytest.raises(NoResultFound):
        client_unauthorized.post("/teams/", json=flight_team(signup, name="Orphan"))

    session.rollback()
    assert session.exec(select(Team).where(Team.name == "Orphan")).all() == []


# --- Pinned before moving team logic into a service (#302) ----------------------


@pytest.mark.parametrize("method", ["get", "put", "delete"])
def test_team_not_found_detail(signup: dict, client_admin: TestClient, method: str):
    body = flight_team(signup) if method == "put" else None
    response = client_admin.request(method, "/teams/99999", json=body)
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json() == {"detail": "Team not found"}


def test_delete_team_returns_no_content(
    signup: dict, client_unauthorized, client_admin
):
    team_id = client_unauthorized.post("/teams/", json=flight_team(signup)).json()["id"]
    response = client_admin.delete(f"/teams/{team_id}")
    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert response.content == b""


def test_read_flight_team_without_golfers(
    league: League, session: Session, server_error_client: TestClient
):
    team = Team(name="Empty Team")
    session.add(team)
    session.flush()
    session.add(FlightTeamLink(flight_id=league.flight_id, team_id=team.id))
    session.commit()

    response = server_error_client.get(f"/teams/{team.id}")
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["golfers"] == []
    assert response.json()["year"] == session.get(Flight, league.flight_id).year
