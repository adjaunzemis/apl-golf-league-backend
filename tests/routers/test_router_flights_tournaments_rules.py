"""Flight and tournament rules, pinned before they move into services (#302)."""

from datetime import datetime, timezone

import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.api import app
from app.models.flight import Flight
from app.models.flight_team_link import FlightTeamLink
from app.models.match import Match
from app.models.round import Round
from app.models.team import Team
from app.models.tournament import Tournament
from app.services.tournaments import compute_team_handicap_scramble
from tests.league_fixture import League


@pytest.fixture()
def client(client_admin) -> TestClient:
    """Like client_admin, but returns server errors as 500 responses."""
    return TestClient(app, raise_server_exceptions=False)


# --- Schedule initialization ---------------------------------------------------


def add_flight(session: Session, num_teams: int, weeks: int = 18) -> Flight:
    flight = Flight(
        name="Scheduled",
        year=2024,
        secretary="Sec",
        signup_start_date=datetime(2024, 3, 1, tzinfo=timezone.utc),
        signup_stop_date=datetime(2024, 4, 1, tzinfo=timezone.utc),
        start_date=datetime(2024, 5, 1, tzinfo=timezone.utc),
        weeks=weeks,
    )
    teams = [Team(name=f"Team {n}") for n in range(num_teams)]
    session.add_all([flight, *teams])
    session.flush()
    session.add_all([FlightTeamLink(flight_id=flight.id, team_id=t.id) for t in teams])
    session.commit()
    return flight


def initialize(client: TestClient, flight_id: int, **options):
    return client.post(
        "/flights/initialize-schedule", json={"flight_id": flight_id} | options
    )


@pytest.mark.parametrize("num_teams", range(5, 12))
def test_initialize_schedule_supported_team_counts(
    session: Session, client_admin: TestClient, num_teams: int
):
    flight = add_flight(session, num_teams)
    response = initialize(client_admin, flight.id)
    assert response.status_code == status.HTTP_200_OK
    matrix = response.json()
    assert len(matrix) == 18
    assert all(len(week) == num_teams for week in matrix)

    session.rollback()
    created = session.exec(select(Match).where(Match.flight_id == flight.id)).all()
    pairings = {(m.week, frozenset((m.home_team_id, m.away_team_id))) for m in created}
    assert len(pairings) == len(created)  # no pairing is added twice


def test_initialize_schedule_bye_week_swaps_teams(
    session: Session, client_admin: TestClient
):
    flight = add_flight(session, 5)
    team_ids = [
        link.team_id
        for link in session.exec(
            select(FlightTeamLink).where(FlightTeamLink.flight_id == flight.id)
        ).all()
    ]
    # In week 1 the fifth team has the bye; ask for it to go to the first team
    response = initialize(
        client_admin, flight.id, bye_weeks_by_team=f'{{"{team_ids[0]}": 1}}'
    )
    assert response.status_code == status.HTTP_200_OK

    session.rollback()
    week_1_teams = {
        team_id
        for m in session.exec(
            select(Match).where(Match.flight_id == flight.id, Match.week == 1)
        ).all()
        for team_id in (m.home_team_id, m.away_team_id)
    }
    assert team_ids[0] not in week_1_teams
    assert team_ids[4] in week_1_teams


@pytest.mark.parametrize(
    "num_teams, weeks, options, detail",
    [
        (5, 18, {"bye_weeks_by_team": '{"99999": 1}'}, "Team id '99999' not valid"),
        (4, 18, {}, "No pre-defined 18-week matchup matrix for 4 teams"),
        (5, 10, {}, "No pre-defined 10-week matchup matrix for 5 teams"),
        (0, 18, {}, "Unable to find teams in flight: Scheduled (2024)"),
    ],
)
def test_initialize_schedule_rejected(
    session: Session,
    client: TestClient,
    num_teams: int,
    weeks: int,
    options: dict,
    detail: str,
):
    flight = add_flight(session, num_teams, weeks)
    response = initialize(client, flight.id, **options)
    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert detail in response.json()["detail"]
    assert session.exec(select(Match)).all() == []


def test_initialize_schedule_bye_week_without_byes(
    session: Session, client: TestClient
):
    flight = add_flight(session, 6)
    team_id = session.exec(select(FlightTeamLink.team_id)).first()
    response = initialize(client, flight.id, bye_weeks_by_team=f'{{"{team_id}": 1}}')
    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json()["detail"] == (
        f"Unable to meet requested bye week for team '{team_id}' - no byes on week '1'!"
    )


def test_initialize_schedule_existing_matches(session: Session, client: TestClient):
    flight = add_flight(session, 5)
    initialize(client, flight.id)
    response = initialize(client, flight.id)
    assert response.status_code == status.HTTP_409_CONFLICT
    assert response.json()["detail"] == (
        f"Matches already exist for flight: 'Scheduled (2024)' (id={flight.id})"
    )


@pytest.mark.parametrize(
    "bye_weeks_by_team",
    ["not json", "[1, 2]", '{"one": 1}', '{"1": "first"}', '{"1": null}'],
)
def test_initialize_schedule_invalid_bye_weeks(
    session: Session, client: TestClient, bye_weeks_by_team: str
):
    flight = add_flight(session, 5)
    response = initialize(client, flight.id, bye_weeks_by_team=bye_weeks_by_team)
    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
    (error,) = response.json()["detail"]
    assert error["loc"] == ["body", "bye_weeks_by_team"]
    assert "must be a JSON object of team id to week number" in error["msg"]
    assert session.exec(select(Match)).all() == []


# --- Flight and tournament reads and writes -------------------------------------


def test_read_flight_includes_divisions_teams_and_matches(
    league: League, client_admin: TestClient
):
    response = client_admin.get(f"/flights/{league.flight_id}")
    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert [d["name"] for d in data["divisions"]] == ["Middle"]
    assert {t["id"] for t in data["teams"]} == {
        league.home_team_id,
        league.away_team_id,
    }
    (match,) = data["matches"]
    assert (match["home_team_id"], match["away_team_id"]) == (
        league.home_team_id,
        league.away_team_id,
    )


@pytest.mark.parametrize("url", ["/flights/99999", "/tournaments/99999"])
def test_read_unknown_flight_or_tournament(client_admin: TestClient, url: str):
    response = client_admin.get(url)
    assert response.status_code == status.HTTP_404_NOT_FOUND
    noun = "Flight" if "flights" in url else "Tournament"
    assert response.json() == {"detail": f"{noun} not found"}


def test_read_tournament_includes_team_rounds(league: League, client_admin):
    response = client_admin.get(f"/tournaments/{league.tournament_id}")
    assert response.status_code == status.HTTP_200_OK
    (team,) = response.json()["teams"]
    assert team["id"] == league.tournament_team_id
    assert len(team["rounds"]) == 1


@pytest.mark.parametrize("noun", ["flights", "tournaments"])
def test_delete_unknown(client_admin: TestClient, noun: str):
    response = client_admin.delete(f"/{noun}/99999")
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json() == {"detail": f"{noun[:-1].title()} not found"}


@pytest.mark.parametrize("noun", ["flights", "tournaments"])
def test_update_unknown(client_admin: TestClient, noun: str):
    response = client_admin.put(f"/{noun}/99999", json={"name": "X", "year": 2024})
    assert response.status_code in (
        status.HTTP_404_NOT_FOUND,
        status.HTTP_422_UNPROCESSABLE_CONTENT,
    )


@pytest.mark.xfail(
    strict=True,
    reason="Deleting a tournament without permission says 'create' #370",
)
def test_delete_tournament_unauthorized_message(
    league: League, client_non_admin: TestClient
):
    response = client_non_admin.delete(f"/tournaments/{league.tournament_id}")
    assert response.json() == {"detail": "User not authorized to delete tournaments"}


def test_delete_tournament_commits(
    league: League, session: Session, client_admin: TestClient
):
    # Without linked records: those block the delete until #326
    tournament = Tournament(name="Bare", year=2024, course_id=league.course_id)
    session.add(tournament)
    session.commit()

    response = client_admin.delete(f"/tournaments/{tournament.id}")
    assert response.json() == {"ok": True}
    session.rollback()
    session.expire_all()
    assert session.get(Tournament, tournament.id) is None


# --- Tournament rounds ---------------------------------------------------------


@pytest.mark.xfail(
    strict=True,
    reason="A tournament round without golfers fails with UnboundLocalError #371",
)
def test_post_tournament_round_without_golfers(
    league: League, session: Session, client: TestClient
):
    rounds_before = len(session.exec(select(Round)).all())
    response = client.post(
        "/tournaments/rounds",
        json={
            "tournament_id": league.tournament_id,
            "date_played": "2024-07-01T00:00:00Z",
            "rounds": [
                {
                    "team_id": league.tournament_team_id,
                    "golfer_ids": [],
                    "golfer_playing_handicap": 5,
                    "course_id": league.course_id,
                    "track_id": league.track_id,
                    "tee_id": league.mens_tee_id,
                    "holes": [],
                }
            ],
        },
    )
    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert len(session.exec(select(Round)).all()) == rounds_before


# --- Tournament handicaps ------------------------------------------------------


@pytest.mark.parametrize(
    "handicaps, expected",
    [
        ([10, 20], round(0.25 * 10 + 0.20 * 10 + 0.15 * 20 + 0.10 * 20)),
        ([30, 10, 20], round(0.25 * 10 + 0.20 * 20 + 0.15 * 20 + 0.10 * 30)),
        ([4, 3, 2, 1], round(0.25 * 1 + 0.20 * 2 + 0.15 * 3 + 0.10 * 4)),
        ([0, 0], 0),
    ],
)
def test_compute_team_handicap_scramble(handicaps: list[int], expected: int):
    assert compute_team_handicap_scramble(handicaps) == expected


@pytest.mark.parametrize("handicaps", [[], [10], [1, 2, 3, 4, 5]])
def test_compute_team_handicap_scramble_team_size(handicaps: list[int]):
    with pytest.raises(ValueError, match=f"team with {len(handicaps)} players"):
        compute_team_handicap_scramble(handicaps)


def test_tournament_handicaps_without_date(
    league: League, session: Session, client: TestClient
):
    tournament = session.get(Tournament, league.tournament_id)
    tournament.date = None
    session.add(tournament)
    session.commit()

    response = client.get(f"/tournaments/handicaps/{league.tournament_id}")
    assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
