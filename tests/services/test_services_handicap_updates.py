"""Handicap updates and their report email, season statistics, and hole-result
corrections (formerly app/tasks)."""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from sqlmodel import Session, select

from app.exceptions import NotFoundError
from app.models.golfer import Golfer
from app.models.hole_result import HoleResult
from app.models.officer import Committee, Officer
from app.models.qualifying_score import QualifyingScoreCreate, QualifyingScoreType
from app.services import handicaps as handicaps_service
from app.services.handicaps import recalculate_hole_results, update_golfer_handicaps
from app.services.seasons import compile_season_statistics
from app.utilities import email
from app.utilities.apl_handicap_system import APLHandicapSystem
from tests.scoring_records import ScoringRecord, days_ago

# --- Handicap updates ----------------------------------------------------------


@pytest.fixture()
def record(session: Session) -> ScoringRecord:
    record = ScoringRecord(session)
    for days, differential in ((40, 20.0), (60, 30.0), (80, 5.0)):
        record.add_round(days_ago(days), differential)
    return record


def update(session: Session, **kwargs):
    kwargs.setdefault("prior_end_date", days_ago(100))
    kwargs.setdefault("new_end_date", days_ago(10))
    return update_golfer_handicaps(session=session, **kwargs)


def test_update_golfer_handicaps(session: Session, record: ScoringRecord):
    updates = update(session)

    expected = APLHandicapSystem().compute_handicap_index(record=[20.0, 30.0, 5.0])
    assert [(u["golfer_id"], u["index_new"]) for u in updates] == [
        (record.golfer.id, expected)
    ]
    session.rollback()  # committed changes survive a rollback
    session.expire_all()
    golfer = session.get(Golfer, record.golfer.id)
    assert golfer.handicap_index == expected
    assert golfer.handicap_index_updated is not None


def test_update_golfer_handicaps_dry_run(session: Session, record: ScoringRecord):
    updates = update(session, dry_run=True)
    assert len(updates) == 1
    session.rollback()
    session.expire_all()
    assert session.get(Golfer, record.golfer.id).handicap_index is None


def test_update_golfer_handicaps_up_to_date(session: Session, record: ScoringRecord):
    update(session)
    # The next update starts where the last one ended: no new rounds, same index
    assert update(session, prior_end_date=days_ago(10)) == []


def test_update_golfer_handicaps_single_golfer(session: Session, record: ScoringRecord):
    assert len(update(session, golfer_id=record.golfer.id)) == 1
    with pytest.raises(NotFoundError, match="Unable to find golfer with id= 99999"):
        update(session, golfer_id=99999)


class FakeMail:
    """Stands in for FastMail and records the messages sent."""

    sent: list = []

    def __init__(self, config):
        pass

    async def send_message(self, message, template_name=None):
        FakeMail.sent.append((message, template_name))


@pytest.fixture()
def mail(monkeypatch: pytest.MonkeyPatch) -> list:
    FakeMail.sent = []
    monkeypatch.setattr(handicaps_service, "FastMail", FakeMail)
    monkeypatch.setattr(handicaps_service, "get_email_config", lambda: None)
    return FakeMail.sent


def test_update_golfer_handicaps_emails_handicappers(
    session: Session, record: ScoringRecord, mail: list
):
    session.add(
        Officer(
            name="Handicapper",
            year=days_ago(10).year,
            committee=Committee.LEAGUE,
            role="Handicapper",
            email="handicapper@example.com",
        )
    )
    session.commit()

    updates = update(session)

    [(message, template_name)] = mail
    assert template_name == "handicap_update_report.html"
    assert message.recipients[0].email == "handicapper@example.com"
    assert message.template_body["updates"] == updates


def test_update_golfer_handicaps_no_handicapper_no_email(
    session: Session, record: ScoringRecord, mail: list
):
    update(session)
    assert mail == []


def test_get_email_config(monkeypatch: pytest.MonkeyPatch):
    settings = SimpleNamespace(
        mail_username="user",
        mail_password="password",
        mail_from_address="league@example.com",
        mail_from_name="APL Golf League",
        mail_server="localhost",
        mail_port=25,
    )
    monkeypatch.setattr(email, "get_settings", lambda: settings)
    email.get_email_config.cache_clear()
    try:
        config = email.get_email_config()
    finally:
        email.get_email_config.cache_clear()

    assert config.MAIL_FROM == "league@example.com"


# --- Season statistics and hole-result corrections -----------------------------
# Both ran into naive-datetime errors until #318.


def test_compile_season_statistics(session: Session):
    record = ScoringRecord(session)
    # In-season rounds (the season runs Apr 21 to Sep 1)
    for month, differential in ((5, 20.0), (6, 30.0), (7, 5.0)):
        record.add_round(datetime(2024, month, 1, tzinfo=timezone.utc), differential)

    stats = compile_season_statistics(session=session, year=2024)

    (golfer_stats,) = stats.values()
    assert golfer_stats.golfer_id == record.golfer.id
    assert golfer_stats.rounds_played == 3
    assert golfer_stats.avg_gross_differential == round((20 + 30 + 5) / 3, 3)
    # Playing handicap is 10 for every round
    assert golfer_stats.avg_net_differential == round((20 + 30 + 5) / 3 - 10, 3)


def test_compile_season_statistics_without_golfers(session: Session):
    assert compile_season_statistics(session=session, year=2024) is not None


def test_recalculate_hole_results(session: Session, record: ScoringRecord):
    # The helper stores hole results with no handicap strokes, although each
    # round has a playing handicap of 10, so every round needs correcting.
    recalculate_hole_results(session=session, year=days_ago(80).year)

    session.rollback()  # committed changes survive a rollback
    session.expire_all()
    ahs = APLHandicapSystem()
    hole_results = session.exec(select(HoleResult)).all()
    assert len(hole_results) == 3
    for hole_result in hole_results:
        strokes = ahs.compute_hole_handicap_strokes(hole_result.hole.stroke_index, 10)
        assert hole_result.handicap_strokes == strokes != 0
        assert hole_result.net_score == hole_result.gross_score - strokes


def test_recalculate_hole_results_dry_run(session: Session, record: ScoringRecord):
    recalculate_hole_results(session=session, year=days_ago(80).year, dry_run=True)
    session.rollback()
    session.expire_all()
    assert all(h.handicap_strokes == 0 for h in session.exec(select(HoleResult)).all())


# --- Update window and qualifying scores -----------------------------------------


@pytest.mark.parametrize("day", [9, 10, 15])  # Sunday, Monday, Saturday
def test_default_update_end(day: int):
    # The Monday after the most recent Sunday, at the same time of day
    now = datetime(2024, 6, day, 15, tzinfo=timezone.utc)
    assert handicaps_service.default_update_end(now) == datetime(
        2024, 6, 10, 15, tzinfo=timezone.utc
    )


def qualifying(golfer_id: int, differential: float) -> QualifyingScoreCreate:
    return QualifyingScoreCreate(
        golfer_id=golfer_id,
        year=2024,
        type=QualifyingScoreType.QUALIFYING_ROUND,
        score_differential=differential,
        date_updated=datetime(2024, 5, 1, tzinfo=timezone.utc),
        date_played=datetime(2024, 5, 1, tzinfo=timezone.utc),
    )


def test_qualifying_scores_set_handicap_from_the_second(
    session: Session, record: ScoringRecord
):
    golfer_id = record.golfer.id
    handicaps_service.create_qualifying_score(session, qualifying(golfer_id, 20.0))
    session.expire_all()
    assert session.get(Golfer, golfer_id).handicap_index is None

    score = handicaps_service.create_qualifying_score(
        session, qualifying(golfer_id, 10.0)
    )
    session.rollback()
    session.expire_all()
    expected = APLHandicapSystem().compute_handicap_index(record=[20.0, 10.0])
    assert session.get(Golfer, golfer_id).handicap_index == expected
    assert handicaps_service.get_qualifying_score(session, score.id).id == score.id

    handicaps_service.delete_qualifying_score(session, score.id)
    session.rollback()
    with pytest.raises(NotFoundError, match="Qualifying score not found"):
        handicaps_service.get_qualifying_score(session, score.id)


def test_qualifying_score_unknown_golfer(session: Session):
    with pytest.raises(NotFoundError, match="no such golfer"):
        handicaps_service.create_qualifying_score(session, qualifying(99999, 10.0))


def test_latest_handicap_index_without_history(session: Session):
    with pytest.raises(NotFoundError, match="No handicap history found"):
        handicaps_service.get_latest_handicap_index(session, 99999)
