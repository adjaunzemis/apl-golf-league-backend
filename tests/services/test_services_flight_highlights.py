"""Flight highlights (#479)."""

from datetime import datetime, timezone

import pytest
from sqlmodel import Session, select

from app.models.flight import FlightHighlightType as Kind
from app.models.hole import Hole
from app.models.hole_result import HoleResult, HoleResultData
from app.models.match import Match, MatchSummary
from app.services import flight_highlights as highlights_service
from tests.league_fixture import League


def summary(
    week: int, home_score: float | None, away_score: float | None
) -> MatchSummary:
    return MatchSummary(
        match_id=100 + week,
        home_team_id=1,
        home_team_name="Home",
        away_team_id=2,
        away_team_name="Away",
        flight_name="Flight",
        week=week,
        home_score=home_score,
        away_score=away_score,
    )


def streaks(*matches: MatchSummary) -> list[tuple[str, int, int]]:
    """Team, week and length of each streak."""
    return [
        (s.team_name, s.week, s.value)
        for s in highlights_service.find_win_streaks(list(matches), {})
    ]


@pytest.mark.parametrize(
    "par, gross, expected",
    [
        (3, 1, Kind.HOLE_IN_ONE),
        (4, 1, Kind.HOLE_IN_ONE),
        (5, 2, Kind.ALBATROSS),
        (4, 2, Kind.EAGLE),
        (5, 3, Kind.EAGLE),
        (4, 3, None),
        (3, 2, None),
        (4, 9, None),
    ],
)
def test_classify_hole(par: int, gross: int, expected: Kind | None):
    hole = HoleResultData(
        hole_result_id=1, round_id=1, hole_id=1, number=1, par=par, gross_score=gross
    )
    assert highlights_service.classify_hole(hole) == expected


def test_get_highlights(session: Session, league: League):
    result = highlights_service.get_highlights(session, league.flight_id)
    assert result.flight_id == league.flight_id
    # Home golfer shot 13; away golfer shot 11 with an ace on the par 3
    assert [(h.type, h.golfer_id, h.value) for h in result.highlights] == [
        (Kind.HOLE_IN_ONE, league.away_golfer_id, 1),
        (Kind.LOW_GROSS, league.away_golfer_id, 11),
        (Kind.LOW_NET, league.away_golfer_id, 11),
    ]
    ace = result.highlights[0]
    assert (ace.week, ace.hole_number, ace.par) == (3, 2, 3)
    assert (ace.team_id, ace.team_name) == (league.away_team_id, "Away Team")
    assert (ace.match_id, ace.round_id) == (league.match_id, league.away_round_id)
    assert ace.date_played.date() == datetime(2024, 6, 1, tzinfo=timezone.utc).date()


def test_get_highlights_limit(session: Session, league: League):
    result = highlights_service.get_highlights(session, league.flight_id, limit=1)
    assert [h.type for h in result.highlights] == [Kind.HOLE_IN_ONE]


def test_get_highlights_without_matches(session: Session, league: League):
    result = highlights_service.get_highlights(session, league.other_flight_id)
    assert result.highlights == []


def test_low_rounds_wait_for_the_week_to_finish(session: Session, league: League):
    session.add(
        Match(
            flight_id=league.flight_id,
            week=3,
            home_team_id=league.home_team_id,
            away_team_id=league.away_team_id,
        )
    )
    session.commit()
    result = highlights_service.get_highlights(session, league.flight_id)
    # The ace shows right away
    assert [h.type for h in result.highlights] == [Kind.HOLE_IN_ONE]


def test_tied_low_rounds_and_corrected_scores(session: Session, league: League):
    """Correcting the away golfer's ace to a 3 removes it and ties the low round."""
    ace = session.exec(
        select(HoleResult)
        .join(Hole)
        .where(HoleResult.round_id == league.away_round_id, Hole.number == 2)
    ).one()
    ace.gross_score = 3
    session.add(ace)
    session.commit()

    result = highlights_service.get_highlights(session, league.flight_id)
    low_gross = [h for h in result.highlights if h.type == Kind.LOW_GROSS]
    assert [(h.golfer_name, h.value) for h in low_gross] == [
        ("Away Golfer", 13),
        ("Home Golfer", 13),
    ]
    # Net scores weren't corrected, so the low net round is unchanged
    low_net = [h for h in result.highlights if h.type == Kind.LOW_NET]
    assert [(h.golfer_name, h.value) for h in low_net] == [("Away Golfer", 11)]
    assert Kind.HOLE_IN_ONE not in [h.type for h in result.highlights]


def test_win_streak_grows_in_place():
    wins = [summary(week, 8, 3) for week in range(1, 6)]
    assert streaks(*wins[:2]) == []
    assert streaks(*wins[:3]) == [("Home", 3, 3)]
    assert streaks(*wins) == [("Home", 5, 5)]


@pytest.mark.parametrize("scores", [(5.5, 5.5), (3, 8)])
def test_tie_or_loss_ends_a_streak(scores: tuple[float, float]):
    wins = [summary(week, 8, 3) for week in (1, 2, 3, 5, 6)]
    assert streaks(*wins, summary(4, *scores)) == [("Home", 3, 3)]


def test_byes_and_unplayed_matches_do_not_end_a_streak():
    # No match in week 2 (bye); week 4 not played yet
    matches = [
        summary(1, 8, 3),
        summary(3, 8, 3),
        summary(4, None, None),
        summary(5, 8, 3),
    ]
    assert streaks(*matches) == [("Home", 5, 3)]


def test_completed_weeks():
    matches = [
        summary(1, 7, 0),  # forfeit
        summary(2, 6, 5),
        summary(2, None, None),
        summary(3, None, None),
    ]
    assert highlights_service.find_completed_weeks(matches) == {1}
