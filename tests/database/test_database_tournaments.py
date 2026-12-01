from sqlmodel import Session

from app.database import tournaments as db_tournaments
from app.models.team_golfer_link import TeamRole
from app.models.tee import TeeGender
from tests.database.conftest import League


def test_get_tournaments(session: Session, league: League):
    tournaments = db_tournaments.get_tournaments(
        session, tournament_ids=[league.tournament_id]
    )

    assert len(tournaments) == 1
    tournament = tournaments[0]
    assert tournament.id == league.tournament_id
    assert tournament.name == "Test Tournament"
    assert tournament.year == 2024
    assert tournament.course_id == league.course_id
    assert tournament.course == "Test Course"
    assert tournament.date is not None
    assert tournament.secretary == "Secretary"
    assert tournament.members_entry_fee == 50.0


def test_get_tournaments_empty(session: Session, league: League):
    assert db_tournaments.get_tournaments(session, tournament_ids=[]) == []
    assert db_tournaments.get_tournaments(session, tournament_ids=[99999]) == []


def test_get_divisions_in_tournaments(session: Session, league: League):
    divisions = db_tournaments.get_divisions_in_tournaments(
        session, tournament_ids=[league.tournament_id]
    )

    assert len(divisions) == 1
    division = divisions[0]
    assert division.id == league.tournament_division_id
    assert division.tournament_id == league.tournament_id
    assert division.name == "Forward"
    assert division.gender == TeeGender.LADIES
    assert division.primary_tee_id == league.ladies_tee_id
    assert division.primary_tee_name == "Red"
    assert division.secondary_tee_id == league.mens_tee_id
    assert division.secondary_tee_name == "Blue"
    assert division.primary_track_name == "Front"


def test_get_divisions_in_tournaments_empty(session: Session, league: League):
    assert (
        db_tournaments.get_divisions_in_tournaments(session, tournament_ids=[99999])
        == []
    )


def test_get_teams_in_tournaments(session: Session, league: League):
    teams = db_tournaments.get_teams_in_tournaments(
        session, tournament_ids=[league.tournament_id]
    )

    assert len(teams) == 1
    team = teams[0]
    assert team.id == league.tournament_team_id
    assert team.name == "Tee Party"
    assert team.tournament_id == league.tournament_id
    assert team.year == 2024
    assert [g.golfer_id for g in team.golfers] == [league.tournament_golfer_id]


def test_get_teams_in_tournaments_empty(session: Session, league: League):
    assert (
        db_tournaments.get_teams_in_tournaments(session, tournament_ids=[99999]) == []
    )


def test_get_tournament_team_golfers_for_teams(session: Session, league: League):
    golfers = db_tournaments.get_tournament_team_golfers_for_teams(
        session, team_ids=[league.tournament_team_id]
    )

    assert len(golfers) == 1
    golfer = golfers[0]
    assert golfer.team_id == league.tournament_team_id
    assert golfer.team_name == "Tee Party"
    assert golfer.golfer_id == league.tournament_golfer_id
    assert golfer.golfer_name == "Tournament Golfer"
    assert golfer.tournament_id == league.tournament_id
    assert golfer.tournament_name == "Test Tournament"
    assert golfer.division_id == league.tournament_division_id
    assert golfer.division_name == "Forward"
    assert golfer.role == TeamRole.CAPTAIN
    assert golfer.year == 2024
    assert golfer.handicap_index is None
    assert golfer.handicap_index_updated is None


def test_get_tournament_team_golfers_for_teams_excludes_flight_teams(
    session: Session, league: League
):
    golfers = db_tournaments.get_tournament_team_golfers_for_teams(
        session, team_ids=[league.home_team_id]
    )
    assert golfers == []
