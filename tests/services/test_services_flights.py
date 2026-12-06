from datetime import datetime, timezone

import pytest
from sqlmodel import Session, select

from app.exceptions import ConflictError, NotFoundError, ValidationError
from app.models.flight import Flight, FlightCreate
from app.models.flight_team_link import FlightTeamLink
from app.models.match import Match
from app.models.team import Team
from app.services import flights as flights_service
from tests.league_fixture import League

# --- Match scheduling ----------------------------------------------------------


@pytest.fixture()
def flight_with_teams(session: Session) -> Flight:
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
    return flight


def schedule(session: Session, flight_id: int, **kwargs):
    return flights_service.initialize_schedule(session, flight_id, **kwargs)


def matches(session: Session, flight_id: int) -> list[Match]:
    return session.exec(select(Match).where(Match.flight_id == flight_id)).all()


def test_initialize_matches(session: Session, flight_with_teams: Flight):
    matrix = schedule(session, flight_with_teams.id)
    assert len(matrix) == 18

    session.rollback()  # committed changes survive a rollback
    created = matches(session, flight_with_teams.id)
    assert {m.week for m in created} == set(range(1, 19))
    # Each pairing is created once per week, even though the matrix lists it
    # for both teams
    pairings = [(m.week, frozenset((m.home_team_id, m.away_team_id))) for m in created]
    assert len(pairings) == len(set(pairings))


def test_initialize_matches_dry_run(session: Session, flight_with_teams: Flight):
    schedule(session, flight_with_teams.id, dry_run=True)
    assert matches(session, flight_with_teams.id) == []


def test_initialize_matches_existing_requires_force(
    session: Session, flight_with_teams: Flight
):
    schedule(session, flight_with_teams.id)
    count = len(matches(session, flight_with_teams.id))
    with pytest.raises(ConflictError, match="Matches already exist for flight"):
        schedule(session, flight_with_teams.id)
    # With force, existing pairings are skipped rather than duplicated
    schedule(session, flight_with_teams.id, force=True)
    assert len(matches(session, flight_with_teams.id)) == count


def test_initialize_matches_errors(session: Session, flight_with_teams: Flight):
    with pytest.raises(NotFoundError, match="Unable to find flight with id=99999"):
        schedule(session, 99999)

    empty = Flight(
        name="Empty",
        year=2024,
        secretary="Sec",
        signup_start_date=datetime(2024, 3, 1, tzinfo=timezone.utc),
        signup_stop_date=datetime(2024, 4, 1, tzinfo=timezone.utc),
        start_date=datetime(2024, 5, 1, tzinfo=timezone.utc),
        weeks=18,
    )
    session.add(empty)
    session.commit()
    with pytest.raises(ValidationError, match="Unable to find teams in flight"):
        schedule(session, empty.id)


# --- Flights -------------------------------------------------------------------


def test_get_flight_data(league: League, session: Session):
    data = flights_service.get_flight_data(session, league.flight_id)
    assert data.id == league.flight_id
    assert [d.name for d in data.divisions] == ["Middle"]
    assert [(m.home_team_id, m.away_team_id) for m in data.matches] == [
        (league.home_team_id, league.away_team_id)
    ]


def test_unknown_flight(league: League, session: Session):
    data = FlightCreate.model_validate(
        session.get(Flight, league.flight_id).model_dump()
    )
    for call in (
        lambda: flights_service.get_flight_data(session, 99999),
        lambda: flights_service.delete_flight(session, 99999),
        lambda: flights_service.update_flight(session, 99999, data),
    ):
        with pytest.raises(NotFoundError, match="Flight not found"):
            call()


def test_update_flight_commits(league: League, session: Session):
    flight = session.get(Flight, league.flight_id)
    data = FlightCreate.model_validate(flight.model_dump() | {"name": "Renamed"})
    flights_service.update_flight(session, league.flight_id, data)
    session.rollback()
    session.expire_all()
    assert session.get(Flight, league.flight_id).name == "Renamed"


# --- Moving teams --------------------------------------------------------------


def test_move_team_unknown_team(league: League, session: Session):
    with pytest.raises(NotFoundError, match="Team not found"):
        flights_service.move_team(session, 99999, league.flight_id)


def test_move_team_with_matches(league: League, session: Session):
    with pytest.raises(ValidationError, match="allocated matches"):
        flights_service.move_team(session, league.home_team_id, league.other_flight_id)


def test_move_team_checks(league: League, session: Session):
    team = Team(name="Unscheduled")
    session.add(team)
    session.flush()
    session.add(FlightTeamLink(flight_id=league.flight_id, team_id=team.id))
    session.commit()

    with pytest.raises(ValidationError, match="already on requested flight"):
        flights_service.move_team(session, team.id, league.flight_id)
    with pytest.raises(NotFoundError, match="New flight not found"):
        flights_service.move_team(session, team.id, 99999)
    with pytest.raises(ValidationError, match="different years"):
        flights_service.move_team(session, team.id, league.other_flight_id)


# --- Schedules -----------------------------------------------------------------


def test_schedules_have_a_row_per_week_and_an_entry_per_team():
    for (weeks, num_teams), matrix in flights_service.MATCHUP_MATRICES.items():
        assert len(matrix) == weeks
        for week in matrix:
            assert len(week) == num_teams
            assert all(o is None or 1 <= o <= num_teams for o in week)


def test_initialize_schedule_returns_copy(session: Session, flight_with_teams: Flight):
    matrix = schedule(session, flight_with_teams.id, dry_run=True)
    matrix[0][0] = 99
    assert flights_service.MATCHUP_MATRICES[(18, 5)][0][0] != 99


# --- Statistics (#382) ----------------------------------------------------------


def test_get_statistics(session: Session, league: League):
    stats = flights_service.get_statistics(session, league.flight_id)
    # Sorted by average gross score: away (11) before home (13)
    assert [(g.golfer_id, g.points_won) for g in stats.golfers] == [
        (league.away_golfer_id, 4.5),
        (league.home_golfer_id, 6.5),
    ]


def test_get_statistics_without_matches(session: Session, league: League):
    assert flights_service.get_statistics(session, league.other_flight_id).golfers == []


def test_ids_come_from_the_url(league: League, session: Session):
    """#407: a create never names a record, and an update changes only the
    flight in the URL."""
    data = FlightCreate.model_validate(
        session.get(Flight, league.flight_id).model_dump()
    )
    with pytest.raises(ValidationError, match="A new flight can't have an id"):
        flights_service.create_flight(session, data)
    with pytest.raises(ValidationError, match="Flight id doesn't match the URL"):
        flights_service.update_flight(session, league.other_flight_id, data)

    renamed = data.model_copy(update={"id": None, "name": "Renamed"})
    flight = flights_service.update_flight(session, league.flight_id, renamed)
    assert (flight.id, flight.name) == (league.flight_id, "Renamed")
