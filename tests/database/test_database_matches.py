from sqlmodel import Session

from app.database import matches as db_matches
from app.models.match import Match, MatchCreate, MatchUpdate
from tests.league_fixture import League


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


def test_get_match_ids(session: Session, league: League):
    other = Match(
        flight_id=league.flight_id,
        week=4,
        home_team_id=league.away_team_id,
        away_team_id=league.home_team_id,
    )
    session.add(other)
    session.commit()

    assert db_matches.get_match_ids(session) == [league.match_id, other.id]
    assert db_matches.get_match_ids(session, offset=1, limit=1) == [other.id]
    # The team filter matches the team at home or away
    for team_id in (league.home_team_id, league.away_team_id):
        assert db_matches.get_match_ids(session, team_id=team_id) == [
            league.match_id,
            other.id,
        ]


def test_get_match_ids_for_year(session: Session, league: League):
    old = Match(
        flight_id=league.other_flight_id,  # a 2023 flight
        week=1,
        home_team_id=league.home_team_id,
        away_team_id=league.away_team_id,
    )
    session.add(old)
    session.commit()

    assert db_matches.get_match_ids_for_year(session, 2024) == [league.match_id]
    assert db_matches.get_match_ids_for_year(session, 2023) == [old.id]
    assert db_matches.get_match_ids_for_year(session, 2022) == []


def test_get_match(session: Session, league: League):
    assert db_matches.get_match(session, league.match_id).week == 3
    assert db_matches.get_match(session, 99999) is None


def test_create_update_delete_match(session: Session, league: League):
    match = db_matches.create_match(
        session,
        MatchCreate(
            flight_id=league.flight_id,
            week=5,
            home_team_id=league.home_team_id,
            away_team_id=league.away_team_id,
        ),
    )
    assert match.id is not None

    updated = db_matches.update_match(session, match.id, MatchUpdate(home_score=8))
    assert updated.home_score == 8
    assert updated.week == 5  # unset fields unchanged
    assert db_matches.update_match(session, 99999, MatchUpdate(week=1)) is None

    assert db_matches.delete_match(session, match.id).id == match.id
    assert db_matches.get_match(session, match.id) is None
    assert db_matches.delete_match(session, 99999) is None


def test_match_writes_do_not_commit(session: Session, league: League):
    db_matches.update_match(session, league.match_id, MatchUpdate(home_score=0))
    session.rollback()
    session.expire_all()
    assert db_matches.get_match(session, league.match_id).home_score == 6.5


def test_get_matches_for_flight(session: Session, league: League):
    assert [
        m.id for m in db_matches.get_matches_for_flight(session, league.flight_id)
    ] == [league.match_id]
    assert db_matches.get_matches_for_flight(session, league.other_flight_id) == []


def test_find_match_between(session: Session, league: League):
    kwargs = dict(flight_id=league.flight_id, week=3)
    for team_id, opponent_id in (
        (league.home_team_id, league.away_team_id),
        (league.away_team_id, league.home_team_id),  # either team at home
    ):
        match = db_matches.find_match_between(
            session, team_id=team_id, opponent_team_id=opponent_id, **kwargs
        )
        assert match.id == league.match_id
    assert (
        db_matches.find_match_between(
            session,
            flight_id=league.flight_id,
            week=4,
            team_id=league.home_team_id,
            opponent_team_id=league.away_team_id,
        )
        is None
    )
