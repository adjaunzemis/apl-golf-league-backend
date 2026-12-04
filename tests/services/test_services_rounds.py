from datetime import date, datetime, timezone

import pytest
from sqlmodel import Session, select

from app.exceptions import NotFoundError, UnprocessableError, ValidationError
from app.models.hole import Hole
from app.models.hole_result import HoleResult, HoleResultUpdate
from app.models.round import (
    Round,
    RoundCreate,
    RoundSubmissionRequest,
    RoundType,
    RoundUpdate,
    ScoringType,
)
from app.models.round_golfer_link import RoundGolferLink
from app.services import rounds as rounds_service
from app.utilities.apl_handicap_system import APLHandicapSystem
from app.utilities.apl_legacy_handicap_system import APLLegacyHandicapSystem
from tests.league_fixture import League

# --- Scoring a hole ------------------------------------------------------------


@pytest.mark.parametrize(
    "par, stroke_index, gross, handicap, expected",
    [
        (4, 1, 4, 0, (0, 4, 4)),  # scratch par
        (4, 1, 5, 1, (1, 5, 4)),  # a stroke on the hardest hole
        (4, 3, 5, 1, (0, 5, 5)),  # strokes go to stroke indexes 1-2 only
        (4, 1, 12, 1, (1, 7, 11)),  # capped at net double bogey (par + 2 + 1)
        (3, 1, 2, 0, (0, 2, 2)),
    ],
)
def test_score_hole(par, stroke_index, gross, handicap, expected):
    score = rounds_service.score_hole(
        APLHandicapSystem(),
        par=par,
        stroke_index=stroke_index,
        gross_score=gross,
        playing_handicap=handicap,
    )
    assert (score.handicap_strokes, score.adjusted_gross_score, score.net_score) == (
        expected
    )


@pytest.mark.parametrize("system", [APLHandicapSystem(), APLLegacyHandicapSystem()])
def test_score_hole_matches_handicap_system(system):
    for par, stroke_index, gross, handicap in [(4, 1, 10, 18), (3, 2, 8, 5)]:
        score = rounds_service.score_hole(
            system,
            par=par,
            stroke_index=stroke_index,
            gross_score=gross,
            playing_handicap=handicap,
        )
        strokes = system.compute_hole_handicap_strokes(stroke_index, handicap)
        assert score.handicap_strokes == strokes
        assert score.net_score == gross - strokes
        assert score.adjusted_gross_score == system.compute_hole_adjusted_gross_score(
            par, stroke_index, gross, handicap
        )


# --- Reads and CRUD ------------------------------------------------------------


def test_get_rounds_includes_flight_and_tournament_rounds(
    league: League, session: Session
):
    round_ids = {r.round_id for r in rounds_service.get_rounds(session)}
    assert round_ids == {
        league.home_round_id,
        league.away_round_id,
        league.tournament_round_id,
    }


def test_get_rounds_for_golfer(league: League, session: Session):
    rounds = rounds_service.get_rounds(session, golfer_id=league.tournament_golfer_id)
    assert [r.round_id for r in rounds] == [league.tournament_round_id]


def test_not_found(session: Session):
    for call, detail in [
        (lambda: rounds_service.get_round(session, 99999), "Round not found"),
        (
            lambda: rounds_service.update_round(session, 99999, RoundUpdate()),
            "Round not found",
        ),
        (lambda: rounds_service.delete_round(session, 99999), "Round not found"),
        (
            lambda: rounds_service.get_hole_result(session, 99999),
            "Hole result not found",
        ),
        (
            lambda: rounds_service.update_hole_result(
                session, 99999, HoleResultUpdate()
            ),
            "Hole result not found",
        ),
        (
            lambda: rounds_service.delete_hole_result(session, 99999),
            "Hole result not found",
        ),
    ]:
        with pytest.raises(NotFoundError, match=detail):
            call()


def test_create_and_update_round_commit(league: League, session: Session):
    round_db = rounds_service.create_round(
        session,
        RoundCreate(
            tee_id=league.mens_tee_id,
            type=RoundType.FLIGHT,
            scoring_type=ScoringType.INDIVIDUAL,
            date_played=datetime(2024, 6, 1, tzinfo=timezone.utc),
            date_updated=datetime(2024, 6, 1, tzinfo=timezone.utc),
        ),
    )
    rounds_service.update_round(
        session, round_db.id, RoundUpdate(tee_id=league.ladies_tee_id)
    )
    session.rollback()
    session.expire_all()
    assert session.get(Round, round_db.id).tee_id == league.ladies_tee_id


# --- Submitting ----------------------------------------------------------------


def submission(league: League, session: Session, **overrides) -> RoundSubmissionRequest:
    holes = session.exec(
        select(Hole).where(Hole.tee_id == league.mens_tee_id).order_by(Hole.number)
    ).all()
    return RoundSubmissionRequest(
        **{
            "date_played": date(2024, 6, 1),
            "round_type": RoundType.FLIGHT,
            "scoring_type": ScoringType.INDIVIDUAL,
            "golfer_id": league.home_golfer_id,
            "team_id": league.home_team_id,
            "course_handicap": 1,  # a stroke on stroke indexes 1-2
            "tee_id": league.mens_tee_id,
            "holes": [
                {
                    "number": h.number,
                    "par": h.par,
                    "stroke_index": h.stroke_index,
                    "gross_score": h.par + 1,
                }
                for h in holes
            ],
        }
        | overrides
    )


def test_submit_round_commits(league: League, session: Session):
    response = rounds_service.submit_round(session, submission(league, session))
    assert response.is_valid
    assert [h.number for h in response.holes] == [1, 2, 3]
    assert [h.handicap_strokes for h in response.holes] == [1, 1, 0]

    session.rollback()
    results = session.exec(
        select(HoleResult).where(HoleResult.round_id == response.round_id)
    ).all()
    assert len(results) == 3


def test_submit_round_unknown_golfer(league: League, session: Session):
    with pytest.raises(NotFoundError, match=r"Golfer \(id=99999\) not found"):
        rounds_service.submit_round(
            session, submission(league, session, golfer_id=99999)
        )


def test_submit_round_hole_count_mismatch(league: League, session: Session):
    data = submission(league, session)
    data.holes = data.holes[:2]
    with pytest.raises(NotFoundError, match="Expected 2 holes, found 3"):
        rounds_service.submit_round(session, data)


def test_submit_round_invalid_scoring(league: League, session: Session):
    data = submission(league, session)
    data.holes[0].gross_score = 0
    with pytest.raises(ValidationError, match="invalid scoring"):
        rounds_service.submit_round(session, data)


# --- Correcting ----------------------------------------------------------------


def test_replace_round_golfer(league: League, session: Session):
    rounds_service.replace_round_golfer(
        session, league.home_round_id, league.away_golfer_id
    )
    session.rollback()
    session.expire_all()
    link = session.exec(
        select(RoundGolferLink).where(RoundGolferLink.round_id == league.home_round_id)
    ).one()
    assert link.golfer_id == league.away_golfer_id


def test_replace_round_golfer_same_golfer(league: League, session: Session):
    with pytest.raises(UnprocessableError, match="already assigned"):
        rounds_service.replace_round_golfer(
            session, league.home_round_id, league.home_golfer_id
        )


def test_update_playing_handicap_rescores_holes(league: League, session: Session):
    rounds_service.update_playing_handicap(
        session, league.home_round_id, league.home_golfer_id, 3
    )
    session.rollback()
    session.expire_all()
    results = session.exec(
        select(HoleResult).where(HoleResult.round_id == league.home_round_id)
    ).all()
    assert {r.handicap_strokes for r in results} == {1}
    assert all(r.net_score == r.gross_score - 1 for r in results)


@pytest.mark.parametrize(
    "golfer_key, handicap, error, detail",
    [
        ("missing", 3, NotFoundError, "Golfer not found"),
        ("away_golfer_id", 3, UnprocessableError, "not assigned to this round"),
        ("home_golfer_id", 4, UnprocessableError, "already 4"),
    ],
)
def test_update_playing_handicap_rejected(
    league: League, session: Session, golfer_key, handicap, error, detail
):
    golfer_id = {**vars(league), "missing": 99999}[golfer_key]
    with pytest.raises(error, match=detail):
        rounds_service.update_playing_handicap(
            session, league.home_round_id, golfer_id, handicap
        )
