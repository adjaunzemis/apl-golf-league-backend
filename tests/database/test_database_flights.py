from datetime import datetime, timezone

import pytest
from sqlmodel import Session

from app.database import flights as db_flights
from app.exceptions import NotFoundError
from app.models.division import DivisionCreate
from app.models.flight import Flight, FlightCreate
from app.models.flight_team_link import FlightTeamLink
from app.models.team_golfer_link import TeamRole
from app.models.tee import TeeGender
from tests.league_fixture import League


def test_get_flights(session: Session, league: League):
    flights = db_flights.get_flights(
        session, flight_ids=[league.flight_id, league.other_flight_id]
    )

    # Ordered by year
    assert [f.id for f in flights] == [league.other_flight_id, league.flight_id]

    old_flight, flight = flights
    assert flight.name == "Test Flight"
    assert flight.year == 2024
    assert flight.course_id == league.course_id
    assert flight.course == "Test Course"
    assert flight.weeks == 10
    assert flight.secretary == "Secretary"
    assert flight.signup_start_date is not None
    assert flight.start_date is not None
    assert old_flight.course_id is None
    assert old_flight.course is None


def test_get_flights_filters_by_id(session: Session, league: League):
    flights = db_flights.get_flights(session, flight_ids=[league.flight_id])
    assert [f.id for f in flights] == [league.flight_id]


def test_get_flights_empty(session: Session, league: League):
    assert db_flights.get_flights(session, flight_ids=[]) == []
    assert db_flights.get_flights(session, flight_ids=[99999]) == []


def test_get_divisions_in_flights(session: Session, league: League):
    divisions = db_flights.get_divisions_in_flights(
        session, flight_ids=[league.flight_id]
    )

    assert len(divisions) == 1
    division = divisions[0]
    assert division.id == league.flight_division_id
    assert division.flight_id == league.flight_id
    assert division.name == "Middle"
    assert division.gender == TeeGender.MENS
    assert division.primary_tee_id == league.mens_tee_id
    assert division.primary_tee_name == "Blue"
    assert division.primary_tee_par == 12
    assert division.primary_tee_rating == 35.5
    assert division.primary_tee_slope == 125
    assert division.primary_track_id == league.track_id
    assert division.primary_track_name == "Front"
    assert division.secondary_tee_id == league.ladies_tee_id
    assert division.secondary_tee_name == "Red"


def test_get_divisions_in_flights_none_linked(session: Session, league: League):
    assert (
        db_flights.get_divisions_in_flights(
            session, flight_ids=[league.other_flight_id]
        )
        == []
    )


def test_get_teams_in_flights(session: Session, league: League):
    teams = db_flights.get_teams_in_flights(session, flight_ids=[league.flight_id])

    teams_by_id = {team.id: team for team in teams}
    assert set(teams_by_id) == {league.home_team_id, league.away_team_id}

    home_team = teams_by_id[league.home_team_id]
    assert home_team.name == "Home Team"
    assert home_team.flight_id == league.flight_id
    assert [g.golfer_id for g in home_team.golfers] == [league.home_golfer_id]

    away_team = teams_by_id[league.away_team_id]
    assert [g.golfer_id for g in away_team.golfers] == [league.away_golfer_id]


def test_get_teams_in_flights_none_linked(session: Session, league: League):
    assert (
        db_flights.get_teams_in_flights(session, flight_ids=[league.other_flight_id])
        == []
    )


def test_get_flight_team_golfers_for_teams(session: Session, league: League):
    golfers = db_flights.get_flight_team_golfers_for_teams(
        session, team_ids=[league.home_team_id]
    )

    assert len(golfers) == 1
    golfer = golfers[0]
    assert golfer.team_id == league.home_team_id
    assert golfer.team_name == "Home Team"
    assert golfer.golfer_id == league.home_golfer_id
    assert golfer.golfer_name == "Home Golfer"
    assert golfer.golfer_email == "home@example.com"
    assert golfer.flight_id == league.flight_id
    assert golfer.flight_name == "Test Flight"
    assert golfer.division_id == league.flight_division_id
    assert golfer.division_name == "Middle"
    assert golfer.role == TeamRole.CAPTAIN
    assert golfer.year == 2024
    assert golfer.handicap_index == 10.2
    assert golfer.handicap_index_updated is not None


def test_get_flight_team_golfers_for_teams_excludes_tournament_teams(
    session: Session, league: League
):
    golfers = db_flights.get_flight_team_golfers_for_teams(
        session, team_ids=[league.tournament_team_id]
    )
    assert golfers == []


def flight_create(**overrides) -> FlightCreate:
    fields = dict(
        name="New Flight",
        year=2025,
        secretary="Sec",
        signup_start_date=datetime(2025, 3, 1, tzinfo=timezone.utc),
        signup_stop_date=datetime(2025, 4, 1, tzinfo=timezone.utc),
        start_date=datetime(2025, 5, 1, tzinfo=timezone.utc),
        weeks=10,
    )
    fields.update(overrides)
    return FlightCreate(**fields)


def test_upsert_flight_creates_with_divisions(session: Session, league: League):
    flight = db_flights.upsert_flight(
        session,
        flight_create(
            divisions=[
                DivisionCreate(
                    name="New",
                    gender=TeeGender.MENS,
                    primary_tee_id=league.mens_tee_id,
                    secondary_tee_id=league.ladies_tee_id,
                )
            ]
        ),
    )
    assert flight.id is not None
    assert [d.name for d in flight.divisions] == ["New"]


def test_upsert_flight_updates(session: Session, league: League):
    flight = db_flights.upsert_flight(
        session, flight_create(id=league.flight_id, name="Renamed")
    )
    assert flight.id == league.flight_id
    assert flight.name == "Renamed"
    assert [d.id for d in flight.divisions] == [league.flight_division_id]


def test_upsert_flight_missing_records(session: Session, league: League):
    with pytest.raises(NotFoundError, match=r"Flight \(id=99999\) not found"):
        db_flights.upsert_flight(session, flight_create(id=99999))
    with pytest.raises(NotFoundError, match=r"Division \(id=99999\) not found"):
        db_flights.upsert_flight(
            session,
            flight_create(
                id=league.flight_id,
                divisions=[
                    DivisionCreate(
                        id=99999,
                        name="New",
                        gender=TeeGender.MENS,
                        primary_tee_id=1,
                        secondary_tee_id=2,
                    )
                ],
            ),
        )


def test_delete_flight(session: Session, league: League):
    assert db_flights.delete_flight(session, league.other_flight_id) is not None
    assert db_flights.get_by_id(session, league.other_flight_id) is None
    assert db_flights.delete_flight(session, 99999) is None


def test_move_team_link(session: Session, league: League):
    link = db_flights.get_team_link(session, league.home_team_id)
    new_link = db_flights.move_team_link(session, link, league.other_flight_id)
    assert new_link.flight_id == league.other_flight_id
    assert db_flights.get_team_link(session, league.home_team_id).flight_id == (
        league.other_flight_id
    )


def test_flight_writes_do_not_commit(session: Session, league: League):
    db_flights.upsert_flight(session, flight_create(id=league.flight_id, name="X"))
    db_flights.delete_flight(session, league.other_flight_id)
    session.rollback()
    session.expire_all()
    assert session.get(Flight, league.flight_id).name == "Test Flight"
    assert session.get(Flight, league.other_flight_id) is not None
    assert session.get(FlightTeamLink, (league.flight_id, league.home_team_id))


def test_get_team_links(session: Session, league: League):
    links = db_flights.get_team_links(session, league.flight_id)
    assert {link.team_id for link in links} == {
        league.home_team_id,
        league.away_team_id,
    }
    assert db_flights.get_team_links(session, league.other_flight_id) == []


# --- Statistics rounds (#382) ---------------------------------------------------


def test_get_match_rounds(session: Session, league: League):
    rows = db_flights.get_match_rounds(session, league.flight_id)
    assert [
        (match.id, rnd.id, golfer.id, link.team_id) for match, rnd, golfer, link in rows
    ] == [
        (
            league.match_id,
            league.home_round_id,
            league.home_golfer_id,
            league.home_team_id,
        ),
        (
            league.match_id,
            league.away_round_id,
            league.away_golfer_id,
            league.away_team_id,
        ),
    ]


def test_get_match_rounds_without_matches(session: Session, league: League):
    assert db_flights.get_match_rounds(session, league.other_flight_id) == []
