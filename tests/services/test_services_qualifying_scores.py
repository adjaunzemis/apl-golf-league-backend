"""Qualifying scores computed on the server (#437)."""

from datetime import date, datetime, timezone

import pytest
from loguru import logger
from sqlmodel import Session, select

from app.exceptions import NotFoundError
from app.models.golfer import Golfer, GolferAffiliation
from app.models.qualifying_score import (
    OfficialHandicapIndexInput,
    QualifyingHoleInput,
    QualifyingRoundInput,
    QualifyingScore,
    QualifyingScoreCreate,
    QualifyingScoreType,
)
from app.models.tee import TeeGender
from app.services import handicaps as handicaps_service
from app.utilities.apl_legacy_handicap_system import APLLegacyHandicapSystem

PARS = [4, 4, 3, 5, 4, 4, 3, 4, 5]  # 36


@pytest.fixture()
def golfer(session: Session) -> Golfer:
    golfer = Golfer(name="Qualifier", affiliation=GolferAffiliation.APL_EMPLOYEE)
    session.add(golfer)
    session.commit()
    return golfer


@pytest.fixture()
def log_messages():
    messages: list[str] = []
    handler_id = logger.add(lambda m: messages.append(m.record["message"]))
    yield messages
    logger.remove(handler_id)


def round_input(golfer_id: int, scores: list[int], **overrides) -> QualifyingRoundInput:
    return QualifyingRoundInput(
        golfer_id=golfer_id,
        date_played=overrides.pop("date_played", date(2026, 7, 1)),
        course_name="Pine Hollow",
        track_name="Front",
        tee_name="White",
        tee_gender=TeeGender.MENS,
        tee_rating=overrides.pop("tee_rating", 35.4),
        tee_slope=overrides.pop("tee_slope", 124),
        holes=[
            QualifyingHoleInput(par=par, gross_score=score)
            for par, score in zip(PARS, scores, strict=True)
        ],
        comment="Played with the captain",
    )


def test_preview_adjusts_holes_to_par_plus_five(golfer: Golfer, session: Session):
    # A 10 on the par 4 first hole counts as 9; a 9 on the par 4 second as 9
    scores = [10, 9, 3, 5, 4, 4, 3, 4, 5]

    preview = handicaps_service.preview_qualifying_round(
        session, round_input(golfer.id, scores)
    )

    assert [h.adjusted_gross_score for h in preview.holes] == [
        9,
        9,
        3,
        5,
        4,
        4,
        3,
        4,
        5,
    ]
    assert [h.max_score for h in preview.holes][:3] == [9, 9, 8]
    assert [h.number for h in preview.holes] == list(range(1, 10))
    assert (preview.tee_par, preview.gross_score, preview.adjusted_gross_score) == (
        36,
        47,
        46,
    )
    # 113 / 124 x (46 - 35.4) = 9.66, to the tenth
    assert preview.score_differential == 9.7
    assert preview.year == 2026
    assert preview.date_played == datetime(2026, 7, 1, 4, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    "rating, slope, expected",
    [
        (36.0, 113, 4.0),  # 40 - 36
        (34.2, 155, 4.2),  # 113 / 155 x 5.8 = 4.23
        (40.5, 55, -1.0),  # 113 / 55 x -0.5 = -1.03
    ],
)
def test_preview_differential(
    golfer: Golfer, session: Session, rating, slope, expected
):
    preview = handicaps_service.preview_qualifying_round(
        session,
        round_input(
            golfer.id, [4, 4, 4, 5, 5, 4, 4, 5, 5], tee_rating=rating, tee_slope=slope
        ),
    )
    assert preview.adjusted_gross_score == 40
    assert preview.score_differential == expected


def test_preview_saves_nothing(golfer: Golfer, session: Session):
    handicaps_service.preview_qualifying_round(session, round_input(golfer.id, PARS))
    session.rollback()
    assert session.exec(select(QualifyingScore)).all() == []


def test_preview_unknown_golfer(session: Session):
    with pytest.raises(NotFoundError, match=r"Golfer \(id=99999\) not found"):
        handicaps_service.preview_qualifying_round(session, round_input(99999, PARS))


def test_create_qualifying_round(golfer: Golfer, session: Session):
    score = handicaps_service.create_qualifying_round(
        session, round_input(golfer.id, [10, 9, 3, 5, 4, 4, 3, 4, 5])
    )

    session.rollback()  # committed
    stored = session.get(QualifyingScore, score.id)
    assert stored.type == QualifyingScoreType.QUALIFYING_ROUND
    assert (stored.year, stored.score_differential) == (2026, 9.7)
    assert (stored.gross_score, stored.adjusted_gross_score, stored.tee_par) == (
        47,
        46,
        36,
    )
    assert (stored.tee_rating, stored.tee_slope, stored.tee_gender) == (
        35.4,
        124,
        TeeGender.MENS,
    )
    assert stored.date_played.replace(tzinfo=timezone.utc) == datetime(
        2026, 7, 1, 4, tzinfo=timezone.utc
    )
    assert stored.comment == "Played with the captain"
    # One qualifying score sets no index
    assert session.get(Golfer, golfer.id).handicap_index is None


def test_second_qualifying_round_sets_index(golfer: Golfer, session: Session):
    first = handicaps_service.create_qualifying_round(
        session, round_input(golfer.id, PARS)
    )
    second = handicaps_service.create_qualifying_round(
        session, round_input(golfer.id, [5] * 9)
    )

    session.rollback()
    expected = APLLegacyHandicapSystem().compute_handicap_index(
        record=[first.score_differential, second.score_differential]
    )
    assert session.get(Golfer, golfer.id).handicap_index == pytest.approx(expected)


def test_official_index_is_two_half_scores(golfer: Golfer, session: Session):
    scores = handicaps_service.create_official_index_scores(
        session,
        OfficialHandicapIndexInput(
            golfer_id=golfer.id,
            handicap_index=12.3,
            date_played=date(2026, 1, 15),
            comment="GHIN",
        ),
    )

    session.rollback()
    stored = session.exec(
        select(QualifyingScore).where(QualifyingScore.golfer_id == golfer.id)
    ).all()
    assert len(scores) == len(stored) == 2
    for score in stored:
        assert score.type == QualifyingScoreType.OFFICIAL_HANDICAP_INDEX
        assert (score.year, score.score_differential, score.comment) == (
            2026,
            6.15,
            "GHIN",
        )
        assert score.date_played.replace(tzinfo=timezone.utc) == datetime(
            2026, 1, 15, 5, tzinfo=timezone.utc
        )
    assert session.get(Golfer, golfer.id).handicap_index == pytest.approx(
        APLLegacyHandicapSystem().compute_handicap_index(record=[6.15, 6.15])
    )


def test_official_index_unknown_golfer(session: Session):
    with pytest.raises(NotFoundError):
        handicaps_service.create_official_index_scores(
            session,
            OfficialHandicapIndexInput(
                golfer_id=99999, handicap_index=10.0, date_played=date(2026, 1, 1)
            ),
        )
    assert session.exec(select(QualifyingScore)).all() == []


@pytest.mark.parametrize("submitted, logged", [(9.66, False), (12.0, True)])
def test_old_shape_logs_differential_mismatch(
    golfer: Golfer, session: Session, log_messages, submitted, logged
):
    score = handicaps_service.create_qualifying_score(
        session,
        QualifyingScoreCreate(
            golfer_id=golfer.id,
            year=2026,
            type=QualifyingScoreType.QUALIFYING_ROUND,
            score_differential=submitted,
            date_updated=datetime(2026, 7, 1, tzinfo=timezone.utc),
            tee_rating=35.4,
            tee_slope=124,
            adjusted_gross_score=46,
        ),
    )

    assert score.score_differential == submitted  # stored as given, for now
    mismatches = [m for m in log_messages if "differs from computed 9.7" in m]
    assert bool(mismatches) == logged
