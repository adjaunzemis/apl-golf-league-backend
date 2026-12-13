from datetime import datetime, timedelta, timezone
from random import random

import pytest
from sqlmodel import Session

from app.database import handicaps as db_handicap
from app.models.golfer import Golfer, GolferAffiliation
from app.models.handicap import HandicapIndex
from app.models.qualifying_score import QualifyingScoreCreate, QualifyingScoreType
from app.models.round import Round, RoundType, ScoringType
from app.models.tee import TeeGender
from tests.scoring_records import ScoringRecord, days_ago, today


def generate_random_number(min_value: float = -5, max_value: float = 36):
    """Generates a random number within the given range."""
    return random() * (max_value - min_value) + min_value


@pytest.mark.parametrize("num_rounds", [0, 1, 5, 10, 20, 30, 40, 50, 100])
def test_get_handicap_history_for_golfer(
    base_records: Session, session: Session, num_rounds: int
):
    # Initialize database with handicap entries (golfer 1 is a base record)
    GOLFER_ID = 1
    session.add_all(
        Round(
            id=idx + 1,
            tee_id=1,
            type=RoundType.FLIGHT,
            scoring_type=ScoringType.INDIVIDUAL,
            date_played=datetime(2024, 6, 1, tzinfo=timezone.utc),
            date_updated=datetime(2024, 6, 1, tzinfo=timezone.utc),
        )
        for idx in range(num_rounds)
    )
    session.flush()
    handicaps: list[HandicapIndex] = []
    for idx in range(num_rounds):
        hcp = HandicapIndex(
            golfer_id=GOLFER_ID,
            round_id=idx + 1,
            date_posted=datetime.now(timezone.utc) - timedelta(days=(num_rounds - idx)),
            round_number=1,
            handicap_index=generate_random_number(),
        )
        session.add(hcp)
        handicaps.append(hcp)

    # Get handicap data from database
    handicaps_db = db_handicap.get_handicap_history_for_golfer(
        session=session, golfer_id=GOLFER_ID
    )

    # Assert return values are correct length, complete, and in expected order
    assert len(handicaps_db) == num_rounds
    assert all(
        [
            handicaps_db[-1].date_posted >= hcp_db.date_posted
            for hcp_db in handicaps_db[:-1]
        ]
    )
    for hcp in handicaps:
        assert hcp.date_posted in [hcp_db.date_posted for hcp_db in handicaps_db]
        assert hcp.handicap_index in [hcp_db.handicap_index for hcp_db in handicaps_db]


# --- get_rounds_in_scoring_record ---------------------------------------------


@pytest.fixture()
def record(session: Session) -> ScoringRecord:
    return ScoringRecord(session)


def test_scoring_record_window_and_order(session: Session, record: ScoringRecord):
    older = record.add_round(days_ago(100), differential=20)
    newer = record.add_round(days_ago(50), differential=10)
    record.add_round(days_ago(10), differential=5)  # after max_date
    record.add_round(days_ago(400), differential=5)  # before min_date
    record.add_round(days_ago(60), differential=5, scoring_type=ScoringType.GROUP)

    rounds = db_handicap.get_rounds_in_scoring_record(
        session,
        golfer_id=record.golfer.id,
        min_date=days_ago(200),
        max_date=days_ago(20),
    )

    # Individual rounds in the window, most recent first
    assert [r.round_id for r in rounds] == [newer.id, older.id]
    assert [r.score_differential for r in rounds] == [10.0, 20.0]


def test_scoring_record_limit(session: Session, record: ScoringRecord):
    for days in (10, 20, 30):
        record.add_round(days_ago(days), differential=days)
    kwargs = dict(golfer_id=record.golfer.id, min_date=days_ago(100), max_date=today())

    limited = db_handicap.get_rounds_in_scoring_record(session, limit=2, **kwargs)
    assert [r.score_differential for r in limited] == [10.0, 20.0]

    unlimited = db_handicap.get_rounds_in_scoring_record(session, limit=None, **kwargs)
    assert len(unlimited) == 3


def test_scoring_record_adds_qualifying_scores_by_year(
    session: Session, record: ScoringRecord
):
    min_date = datetime(2024, 6, 1, tzinfo=timezone.utc)
    record.add_round(datetime(2024, 7, 1, tzinfo=timezone.utc), differential=10)
    # Played before min_date but in the same year: included (intentional, see #301)
    record.add_qualifying_score(
        2024, datetime(2024, 3, 1, tzinfo=timezone.utc), differential=15.0
    )
    # From an earlier year: excluded
    record.add_qualifying_score(
        2023, datetime(2023, 9, 1, tzinfo=timezone.utc), differential=25.0
    )

    rounds = db_handicap.get_rounds_in_scoring_record(
        session,
        golfer_id=record.golfer.id,
        min_date=min_date,
        max_date=datetime(2024, 12, 31, tzinfo=timezone.utc),
    )

    assert [r.score_differential for r in rounds] == [10.0, 15.0]
    qualifying = rounds[1]
    assert qualifying.round_type == RoundType.QUALIFYING
    assert qualifying.course_name == "Qualifying Score: Qualifying Course"


def test_scoring_record_skips_qualifying_scores_with_two_rounds(
    session: Session, record: ScoringRecord
):
    record.add_round(datetime(2024, 7, 1, tzinfo=timezone.utc), differential=10)
    record.add_round(datetime(2024, 8, 1, tzinfo=timezone.utc), differential=12)
    record.add_qualifying_score(
        2024, datetime(2024, 7, 15, tzinfo=timezone.utc), differential=15.0
    )

    rounds = db_handicap.get_rounds_in_scoring_record(
        session,
        golfer_id=record.golfer.id,
        min_date=datetime(2024, 1, 1, tzinfo=timezone.utc),
        max_date=datetime(2024, 12, 31, tzinfo=timezone.utc),
    )

    assert all(r.round_type != RoundType.QUALIFYING for r in rounds)
    assert len(rounds) == 2


def test_scoring_record_empty(session: Session, record: ScoringRecord):
    rounds = db_handicap.get_rounds_in_scoring_record(
        session, golfer_id=record.golfer.id, min_date=days_ago(100), max_date=today()
    )
    assert rounds == []


# --- Qualifying scores -----------------------------------------------------------


def qualifying_score_create(golfer_id: int, year: int = 2024) -> QualifyingScoreCreate:
    return QualifyingScoreCreate(
        golfer_id=golfer_id,
        year=year,
        type=QualifyingScoreType.QUALIFYING_ROUND,
        score_differential=12.5,
        date_updated=datetime(year, 5, 1, tzinfo=timezone.utc),
    )


def test_qualifying_score_crud(session: Session):
    golfer = Golfer(name="Qualifier", affiliation=GolferAffiliation.APL_EMPLOYEE)
    session.add(golfer)
    session.commit()

    created = db_handicap.create_qualifying_score(
        session, qualifying_score_create(golfer.id)
    )
    db_handicap.create_qualifying_score(
        session, qualifying_score_create(golfer.id, 2023)
    )
    assert created.id is not None
    assert (
        db_handicap.get_qualifying_score(session, created.id).score_differential == 12.5
    )
    assert db_handicap.get_qualifying_score(session, 99999) is None

    assert len(db_handicap.get_qualifying_scores_for_golfer(session, golfer.id)) == 2
    assert db_handicap.get_qualifying_scores_for_golfer(session, 99999) == []

    (row,) = db_handicap.get_qualifying_scores_with_golfers(session, 2024)
    assert row[0].id == created.id
    assert row[1].name == "Qualifier"

    assert db_handicap.delete_qualifying_score(session, created.id).id == created.id
    assert db_handicap.get_qualifying_score(session, created.id) is None
    assert db_handicap.delete_qualifying_score(session, 99999) is None

    # Nothing is committed
    session.rollback()
    assert db_handicap.get_qualifying_scores_for_golfer(session, golfer.id) == []


@pytest.mark.parametrize("tee_gender", [*TeeGender, None])
def test_qualifying_score_stores_tee_gender(session: Session, tee_gender):
    golfer = Golfer(name="Qualifier", affiliation=GolferAffiliation.APL_EMPLOYEE)
    session.add(golfer)
    session.commit()

    created = db_handicap.create_qualifying_score(
        session,
        qualifying_score_create(golfer.id).model_copy(
            update={"tee_gender": tee_gender}
        ),
    )
    session.commit()
    session.expire_all()  # read the stored value, not the object in the session

    assert (
        db_handicap.get_qualifying_score(session, created.id).tee_gender == tee_gender
    )
