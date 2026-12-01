from sqlmodel import Session

from app.database import flights as db_flights
from app.models.team_golfer_link import TeamRole
from app.models.tee import TeeGender
from tests.database.conftest import League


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
