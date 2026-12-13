"""Match previews and blank match scorecards (#434)."""

from datetime import datetime, timezone

import pytest
from loguru import logger
from sqlmodel import Session, select

from app.exceptions import NotFoundError, ValidationError
from app.models.course import Course
from app.models.match import Match, MatchHoleWinner, MatchInput
from app.models.match_round_link import MatchRoundLink
from app.models.team_golfer_link import TeamGolferLink, TeamRole
from app.models.tee import Tee, TeeGender
from app.models.track import Track
from app.services import matches as matches_service
from tests.league_fixture import League, set_playing_handicap
from tests.services.test_services_matches import match_input, set_gross_scores

DATE_PLAYED = datetime(2024, 6, 20, tzinfo=timezone.utc)


def set_scores(
    session: Session, data: MatchInput, home: list[int], away: list[int]
) -> None:
    """Gross scores for holes 1-3 of the home and away rounds."""
    for round_input, scores in zip(data.rounds, (home, away), strict=True):
        set_gross_scores(session, round_input, dict(enumerate(scores, start=1)))


@pytest.fixture()
def open_match(league: League, session: Session) -> Match:
    match = Match(
        flight_id=league.flight_id,
        week=4,
        home_team_id=league.home_team_id,
        away_team_id=league.away_team_id,
    )
    session.add(match)
    session.commit()
    return match


@pytest.fixture(autouse=True)
def golfers_play_to_4(league: League, session: Session) -> None:
    for golfer_id in (league.home_golfer_id, league.away_golfer_id):
        set_playing_handicap(session, league.mens_tee_id, golfer_id, 4)


# --- Preview --------------------------------------------------------------------


def test_preview_matches_posting(league: League, open_match: Match, session: Session):
    data = match_input(session, league, open_match)
    set_scores(session, data, home=[3, 3, 5], away=[4, 4, 4])

    preview = matches_service.preview_match(session, open_match.id, data)

    assert preview.is_valid
    assert [r.playing_handicap for r in preview.rounds] == [4, 4]
    assert all(r.is_valid for r in preview.rounds)
    assert [h.handicap_strokes for h in preview.rounds[0].holes] == [1, 1, 1]
    assert [h.max_gross_score for h in preview.rounds[0].holes] == [9, 7, 11]
    # Nothing is saved
    session.rollback()
    assert not session.exec(
        select(MatchRoundLink).where(MatchRoundLink.match_id == open_match.id)
    ).all()

    posted = matches_service.post_rounds(session, data)

    assert (preview.home_score, preview.away_score) == (
        posted.home_score,
        posted.away_score,
    )
    assert preview.hole_results == posted.hole_results
    assert preview.winner == posted.winner == MatchHoleWinner.HOME
    assert preview.winner_team_id == posted.winner_team_id == league.home_team_id


def test_preview_partly_entered(league: League, open_match: Match, session: Session):
    data = match_input(session, league, open_match)
    set_scores(session, data, home=[4, 0, 0], away=[5, 0, 0])

    preview = matches_service.preview_match(session, open_match.id, data)

    assert not preview.is_valid
    assert [h.is_valid for h in preview.rounds[0].holes] == [True, False, False]
    # Team strokes are shown for every hole; no points until all are entered
    assert len(preview.hole_results) == 3
    assert preview.hole_results[0].winner == MatchHoleWinner.HOME
    assert (preview.home_score, preview.away_score) == (None, None)
    assert (preview.winner, preview.winner_team_id) == (None, None)


def test_preview_score_out_of_range(
    league: League, open_match: Match, session: Session
):
    data = match_input(session, league, open_match)
    set_scores(session, data, home=[4, 4, 4], away=[4, 8, 4])  # hole 2 allows 1-7

    preview = matches_service.preview_match(session, open_match.id, data)

    assert not preview.is_valid
    assert [r.is_valid for r in preview.rounds] == [True, False]
    assert preview.home_score is None


def test_preview_one_team(league: League, open_match: Match, session: Session):
    data = match_input(session, league, open_match)
    data.rounds = data.rounds[:1]

    preview = matches_service.preview_match(session, open_match.id, data)

    assert not preview.is_valid
    assert preview.hole_results == []
    assert len(preview.rounds) == 1


def test_preview_uses_computed_playing_handicap_without_logging(
    league: League, open_match: Match, session: Session
):
    data = match_input(session, league, open_match)
    data.rounds[0].golfer_playing_handicap = 12
    messages: list[str] = []
    handler_id = logger.add(lambda m: messages.append(m.record["message"]))
    try:
        preview = matches_service.preview_match(session, open_match.id, data)
    finally:
        logger.remove(handler_id)

    assert preview.rounds[0].playing_handicap == 4
    assert not any("playing handicap" in m for m in messages)


def test_preview_other_match(league: League, open_match: Match, session: Session):
    data = match_input(session, league, open_match)
    with pytest.raises(ValidationError, match="is not for match"):
        matches_service.preview_match(session, league.match_id, data)


def test_preview_missing_match(league: League, open_match: Match, session: Session):
    data = match_input(session, league, open_match, match_id=99999)
    with pytest.raises(NotFoundError, match=r"Match \(id=99999\) not found"):
        matches_service.preview_match(session, 99999, data)


# --- Scorecard ------------------------------------------------------------------


def test_scorecard(league: League, open_match: Match, session: Session):
    card = matches_service.get_match_scorecard(
        session, open_match.id, league.track_id, DATE_PLAYED
    )

    assert (card.match_id, card.flight_id, card.week, card.track_id) == (
        open_match.id,
        league.flight_id,
        4,
        league.track_id,
    )
    assert card.home_team.team_id == league.home_team_id
    assert card.away_team.team_id == league.away_team_id
    (home,) = card.home_team.golfers
    assert home.golfer_id == league.home_golfer_id
    assert home.role == TeamRole.CAPTAIN
    # The flight division's primary tee is on the track
    assert home.tee_id == league.mens_tee_id
    assert (home.handicap_index, home.playing_handicap) == (3.6, 4)
    assert [h.handicap_strokes for h in home.holes] == [1, 1, 1]
    assert [h.max_strokes for h in home.holes] == [9, 7, 11]


def test_scorecard_golfer_without_index(
    league: League, open_match: Match, session: Session
):
    from app.models.golfer import Golfer

    golfer = session.get(Golfer, league.away_golfer_id)
    golfer.handicap_index = None
    session.add(golfer)
    session.commit()

    card = matches_service.get_match_scorecard(
        session, open_match.id, league.track_id, DATE_PLAYED
    )

    (away,) = card.away_team.golfers
    assert away.tee_id == league.mens_tee_id
    assert away.playing_handicap is None
    assert [h.handicap_strokes for h in away.holes] == [0, 0, 0]


def test_scorecard_substitutes_last_without_flight_tee(
    league: League, open_match: Match, session: Session
):
    # A substitute in a division that isn't the flight's has no tee
    session.add(
        TeamGolferLink(
            team_id=league.home_team_id,
            golfer_id=league.tournament_golfer_id,
            division_id=league.tournament_division_id,
            role=TeamRole.SUBSTITUTE,
        )
    )
    session.commit()

    card = matches_service.get_match_scorecard(
        session, open_match.id, league.track_id, DATE_PLAYED
    )

    home, substitute = card.home_team.golfers
    assert home.golfer_id == league.home_golfer_id
    assert substitute.golfer_id == league.tournament_golfer_id
    assert substitute.role == TeamRole.SUBSTITUTE
    assert substitute.tee_id is None
    assert substitute.playing_handicap is None
    assert substitute.holes == []


def test_scorecard_track_without_division_tees(
    league: League, open_match: Match, session: Session
):
    course = session.get(Course, league.course_id)
    track = Track(name="Back", course_id=course.id)
    session.add(track)
    session.flush()
    session.add(
        Tee(
            name="Gold",
            gender=TeeGender.MENS,
            rating=36.0,
            slope=130,
            par=36,
            track_id=track.id,
        )
    )
    session.commit()

    card = matches_service.get_match_scorecard(
        session, open_match.id, track.id, DATE_PLAYED
    )

    (home,) = card.home_team.golfers
    assert home.tee_id is None


def test_scorecard_track_without_tees(
    league: League, open_match: Match, session: Session
):
    track = Track(name="Empty", course_id=league.course_id)
    session.add(track)
    session.commit()
    with pytest.raises(ValidationError, match="has no tees"):
        matches_service.get_match_scorecard(
            session, open_match.id, track.id, DATE_PLAYED
        )


@pytest.mark.parametrize(
    "missing, detail", [("match", "Match not found"), ("track", "not found")]
)
def test_scorecard_not_found(
    league: League, open_match: Match, session: Session, missing, detail
):
    with pytest.raises(NotFoundError, match=detail):
        matches_service.get_match_scorecard(
            session,
            99999 if missing == "match" else open_match.id,
            99999 if missing == "track" else league.track_id,
            DATE_PLAYED,
        )
