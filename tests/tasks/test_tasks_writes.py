"""Tasks that write to the database: handicap updates and match scheduling."""

import asyncio
from datetime import datetime, timezone

import pytest
from sqlalchemy.exc import StatementError
from sqlmodel import Session, select

from app.models.flight import Flight
from app.models.flight_team_link import FlightTeamLink
from app.models.golfer import Golfer
from app.models.match import Match
from app.models.team import Team
from app.tasks.handicaps import recalculate_hole_results, update_golfer_handicaps
from app.tasks.matches import initialize_matches_for_flight
from app.tasks.seasons import compile_season_statistics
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
    return asyncio.run(update_golfer_handicaps(session=session, **kwargs))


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
    with pytest.raises(ValueError, match="Unable to find golfer with id= 99999"):
        update(session, golfer_id=99999)


# --- Match scheduling ----------------------------------------------------------


@pytest.fixture()
def flight_with_teams(session: Session) -> Flight:
    flight = Flight(
        name="Scheduled",
        year=2024,
        secretary="Sec",
        signup_start_date=datetime(2024, 3, 1, tzinfo=timezone.utc),
        signup_stop_date=datetime(2024, 4, 1, tzinfo=timezone.utc),
        start_date=datetime(2024, 5, 1, tzinfo=timezone.utc),
        weeks=18,
    )
    teams = [Team(name=f"Team {n}") for n in range(5)]
    session.add_all([flight, *teams])
    session.flush()
    session.add_all([FlightTeamLink(flight_id=flight.id, team_id=t.id) for t in teams])
    session.commit()
    return flight


def schedule(session: Session, flight_id: int, **kwargs):
    return asyncio.run(
        initialize_matches_for_flight(session=session, flight_id=flight_id, **kwargs)
    )


def matches(session: Session, flight_id: int) -> list[Match]:
    return session.exec(select(Match).where(Match.flight_id == flight_id)).all()


def test_initialize_matches(session: Session, flight_with_teams: Flight):
    matrix = schedule(session, flight_with_teams.id)
    assert len(matrix) == 18

    session.rollback()  # committed changes survive a rollback
    created = matches(session, flight_with_teams.id)
    assert {m.week for m in created} == set(range(1, 19))
    # Each pairing is created once per week, even though the matrix lists it
    # for both teams
    pairings = [(m.week, frozenset((m.home_team_id, m.away_team_id))) for m in created]
    assert len(pairings) == len(set(pairings))


def test_initialize_matches_dry_run(session: Session, flight_with_teams: Flight):
    schedule(session, flight_with_teams.id, dry_run=True)
    assert matches(session, flight_with_teams.id) == []


def test_initialize_matches_existing_requires_force(
    session: Session, flight_with_teams: Flight
):
    schedule(session, flight_with_teams.id)
    count = len(matches(session, flight_with_teams.id))
    with pytest.raises(ValueError, match="Matches already exist for flight"):
        schedule(session, flight_with_teams.id)
    # With force, existing pairings are skipped rather than duplicated
    schedule(session, flight_with_teams.id, force=True)
    assert len(matches(session, flight_with_teams.id)) == count


def test_initialize_matches_errors(session: Session, flight_with_teams: Flight):
    with pytest.raises(ValueError, match="Unable to find flight with id=99999"):
        schedule(session, 99999)

    empty = Flight(
        name="Empty",
        year=2024,
        secretary="Sec",
        signup_start_date=datetime(2024, 3, 1, tzinfo=timezone.utc),
        signup_stop_date=datetime(2024, 4, 1, tzinfo=timezone.utc),
        start_date=datetime(2024, 5, 1, tzinfo=timezone.utc),
        weeks=18,
    )
    session.add(empty)
    session.commit()
    with pytest.raises(ValueError, match="Unable to find teams in flight"):
        schedule(session, empty.id)


# --- Tasks blocked by naive datetimes ------------------------------------------

NAIVE_DATETIME = (
    "Pre-existing bug since sqlmodel 0.0.50 (#241): the task queries rounds with "
    "naive datetimes, which SQLModel rejects. Tracked in #318."
)


@pytest.mark.xfail(strict=True, raises=StatementError, reason=NAIVE_DATETIME)
def test_compile_season_statistics(session: Session, record: ScoringRecord):
    compile_season_statistics(session=session, year=days_ago(40).year)


def test_compile_season_statistics_without_golfers(session: Session):
    assert compile_season_statistics(session=session, year=2024) is not None


@pytest.mark.xfail(strict=True, raises=StatementError, reason=NAIVE_DATETIME)
def test_recalculate_hole_results(session: Session, record: ScoringRecord):
    recalculate_hole_results(session=session, year=days_ago(40).year)
