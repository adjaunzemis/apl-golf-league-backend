"""Match previews and blank match scorecards (#434)."""

from datetime import datetime, timezone

import pytest
from sqlmodel import Session, select

from app.exceptions import NotFoundError, ValidationError
from app.models.course import Course
from app.models.golfer import Golfer
from app.models.match import Match, MatchHoleWinner, MatchInput, MatchPreviewInput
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


# --- The match so far (#488) ------------------------------------------------------
# Equal playing handicaps, so no team strokes: net is gross. A won hole is 1
# point, a tie 0.5 each, and the total net 2 points.


def progress_of(session: Session, league: League, match: Match, home, away):
    data = match_input(session, league, match)
    set_scores(session, data, home=home, away=away)
    return matches_service.preview_match(session, match.id, data).progress


def test_progress_without_scores(league: League, open_match: Match, session: Session):
    progress = progress_of(session, league, open_match, [0, 0, 0], [0, 0, 0])

    assert progress.holes_complete == []
    assert (progress.home_hole_points, progress.away_hole_points) == (0, 0)
    assert (progress.home_net_total, progress.away_net_total) == (0, 0)


def test_progress_some_holes(league: League, open_match: Match, session: Session):
    progress = progress_of(session, league, open_match, [3, 4, 0], [4, 4, 0])

    assert progress.holes_complete == [1, 2]
    assert (progress.home_hole_points, progress.away_hole_points) == (1.5, 0.5)
    assert (progress.home_net_total, progress.away_net_total) == (7, 8)


def test_progress_skips_a_hole_with_a_score_missing(
    league: League, open_match: Match, session: Session
):
    # Hole 2 has only the home score: not a tie
    progress = progress_of(session, league, open_match, [3, 4, 0], [4, 0, 0])

    assert progress.holes_complete == [1]
    assert (progress.home_hole_points, progress.away_hole_points) == (1, 0)
    assert (progress.home_net_total, progress.away_net_total) == (3, 4)


def test_progress_holes_out_of_order(
    league: League, open_match: Match, session: Session
):
    progress = progress_of(session, league, open_match, [0, 0, 5], [0, 0, 4])

    assert progress.holes_complete == [3]
    assert (progress.home_hole_points, progress.away_hole_points) == (0, 1)
    assert (progress.home_net_total, progress.away_net_total) == (5, 4)


def test_progress_skips_a_score_out_of_range(
    league: League, open_match: Match, session: Session
):
    progress = progress_of(session, league, open_match, [4, 4, 4], [4, 8, 4])

    assert progress.holes_complete == [1, 3]
    assert (progress.home_hole_points, progress.away_hole_points) == (1, 1)


def test_progress_golfer_without_index(
    league: League, open_match: Match, session: Session
):
    golfer = session.get(Golfer, league.away_golfer_id)
    golfer.handicap_index = None
    session.add(golfer)
    session.commit()

    assert progress_of(session, league, open_match, [3, 4, 5], [4, 4, 4]) is None


def test_progress_one_team(league: League, open_match: Match, session: Session):
    data = match_input(session, league, open_match)
    data.rounds = data.rounds[:1]

    assert matches_service.preview_match(session, open_match.id, data).progress is None


@pytest.mark.parametrize(
    "home, away",
    [([3, 3, 5], [4, 4, 4]), ([4, 4, 4], [4, 4, 4]), ([5, 4, 3], [3, 4, 4])],
)
def test_progress_complete_adds_up_to_the_score(
    league: League, open_match: Match, session: Session, home, away
):
    data = match_input(session, league, open_match)
    set_scores(session, data, home=home, away=away)
    preview = matches_service.preview_match(session, open_match.id, data)
    progress = preview.progress

    assert progress.holes_complete == [1, 2, 3]
    if progress.home_net_total < progress.away_net_total:
        net_points = (2, 0)
    elif progress.away_net_total < progress.home_net_total:
        net_points = (0, 2)
    else:
        net_points = (1, 1)
    assert (
        progress.home_hole_points + net_points[0],
        progress.away_hole_points + net_points[1],
    ) == (preview.home_score, preview.away_score)


def test_preview_uses_computed_playing_handicap(
    league: League, open_match: Match, session: Session
):
    preview = matches_service.preview_match(
        session, open_match.id, match_input(session, league, open_match)
    )

    assert [r.playing_handicap for r in preview.rounds] == [4, 4]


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


# --- Without a match, and golfers without an index -------------------------------


def preview_input(session: Session, league: League, open_match: Match):
    data = match_input(session, league, open_match)
    return MatchPreviewInput(
        home_team_id=league.home_team_id,
        away_team_id=league.away_team_id,
        date_played=DATE_PLAYED,
        rounds=data.rounds,
    )


def test_preview_rounds_blank_card(league: League, open_match: Match, session: Session):
    data = preview_input(session, league, open_match)
    set_scores(session, data, home=[0, 0, 0], away=[0, 0, 0])
    away = session.get(Golfer, league.away_golfer_id)
    away.handicap_index = 1.8  # plays to 2
    session.add(away)
    session.commit()

    preview = matches_service.preview_rounds(session, data)

    assert preview.match_id is None
    assert [r.playing_handicap for r in preview.rounds] == [4, 2]
    # Team strokes: the home team gets 4 - 2 = 2, doubled to 4 over the 18
    # stroke indexes: one on each of holes 1-3
    assert [h.home_team_handicap_strokes for h in preview.hole_results] == [1, 1, 1]
    assert [h.away_team_handicap_strokes for h in preview.hole_results] == [0, 0, 0]
    assert [h.handicap_strokes for h in preview.rounds[1].holes] == [1, 1, 1]
    assert not preview.is_valid
    assert preview.home_score is None


def test_preview_rounds_scored(league: League, open_match: Match, session: Session):
    data = preview_input(session, league, open_match)
    set_scores(session, data, home=[3, 3, 5], away=[4, 4, 4])

    preview = matches_service.preview_rounds(session, data)

    assert preview.is_valid
    assert preview.winner == MatchHoleWinner.HOME
    assert preview.winner_team_id == league.home_team_id


def test_preview_rounds_golfer_without_index(
    league: League, open_match: Match, session: Session
):
    golfer = session.get(Golfer, league.away_golfer_id)
    golfer.handicap_index = None
    session.add(golfer)
    session.commit()
    data = preview_input(session, league, open_match)

    preview = matches_service.preview_rounds(session, data)

    away = preview.rounds[1]
    assert away.playing_handicap is None
    assert [h.handicap_strokes for h in away.holes] == [0, 0, 0]
    assert not away.is_valid
    assert not preview.is_valid


def test_preview_rounds_rejected(league: League, open_match: Match, session: Session):
    data = preview_input(session, league, open_match)
    with pytest.raises(ValidationError, match="must be different"):
        matches_service.preview_rounds(
            session, data.model_copy(update={"away_team_id": league.home_team_id})
        )
    with pytest.raises(NotFoundError, match=r"Team \(id=99999\) not found"):
        matches_service.preview_rounds(
            session, data.model_copy(update={"away_team_id": 99999})
        )
    with pytest.raises(ValidationError, match="not one of the teams playing"):
        matches_service.preview_rounds(
            session,
            data.model_copy(update={"away_team_id": league.tournament_team_id}),
        )


def test_post_rounds_without_any_playing_handicap(
    league: League, open_match: Match, session: Session
):
    golfer = session.get(Golfer, league.away_golfer_id)
    golfer.handicap_index = None
    session.add(golfer)
    session.commit()
    data = match_input(session, league, open_match)

    with pytest.raises(ValidationError, match="Cannot score the round for Away Golfer"):
        matches_service.post_rounds(session, data)
