from sqlmodel import Session

from app.database import matches as db_matches
from tests.database.conftest import League


def test_get_matches_by_ids(session: Session, league: League):
    matches = db_matches.get_matches_by_ids(session, match_ids=[league.match_id])

    assert len(matches) == 1
    match = matches[0]
    assert match.match_id == league.match_id
    assert match.flight_name == "Test Flight"
    assert match.week == 3
    assert match.home_team_id == league.home_team_id
    assert match.home_team_name == "Home Team"
    assert match.away_team_id == league.away_team_id
    assert match.away_team_name == "Away Team"
    assert match.home_score == 6.5
    assert match.away_score == 4.5

    # Rounds for the match are attached
    assert {r.round_id for r in match.rounds} == {
        league.home_round_id,
        league.away_round_id,
    }
    assert all(r.match_id == league.match_id for r in match.rounds)


def test_get_matches_by_ids_empty(session: Session, league: League):
    assert db_matches.get_matches_by_ids(session, match_ids=[]) == []
    assert db_matches.get_matches_by_ids(session, match_ids=[99999]) == []


def test_get_matches_for_teams(session: Session, league: League):
    for team_id in (league.home_team_id, league.away_team_id):
        matches = db_matches.get_matches_for_teams(session, team_ids=[team_id])
        assert [m.match_id for m in matches] == [league.match_id]


def test_get_matches_for_teams_without_matches(session: Session, league: League):
    assert (
        db_matches.get_matches_for_teams(session, team_ids=[league.tournament_team_id])
        == []
    )
