from datetime import datetime, timezone

import pytest
from loguru import logger
from sqlmodel import Session, select

from app.exceptions import ConflictError, NotFoundError, ValidationError
from app.models.flight import Flight
from app.models.golfer import Golfer
from app.models.hole import Hole
from app.models.hole_result import HoleResult
from app.models.match import (
    Match,
    MatchCreate,
    MatchHoleWinner,
    MatchInput,
    MatchUpdate,
)
from app.models.match_round_link import MatchRoundLink
from app.models.round import HoleResultInput, RoundInput
from app.models.round_golfer_link import RoundGolferLink
from app.services import matches as matches_service
from app.utilities.handicap_systems import get_handicap_system_for_year
from tests.league_fixture import League, set_playing_handicap


@pytest.fixture(autouse=True)
def golfers_play_to_4(league: League, session: Session) -> None:
    """Both golfers' indexes give the playing handicap 4 the tests post, now
    that the server computes it (#433)."""
    for golfer_id in (league.home_golfer_id, league.away_golfer_id):
        set_playing_handicap(session, league.mens_tee_id, golfer_id, 4)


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


def match_input(
    session: Session, league: League, match: Match, **overrides
) -> MatchInput:
    holes = session.exec(select(Hole).where(Hole.tee_id == league.mens_tee_id)).all()

    def round_input(team_id: int, golfer_id: int) -> RoundInput:
        return RoundInput(
            team_id=team_id,
            golfer_ids=[golfer_id],
            golfer_playing_handicap=4,
            course_id=league.course_id,
            track_id=league.track_id,
            tee_id=league.mens_tee_id,
            holes=[HoleResultInput(hole_id=h.id, gross_score=4) for h in holes],
        )

    return MatchInput(
        **{
            "match_id": match.id,
            "flight_id": league.flight_id,
            "week": match.week,
            "date_played": datetime(2024, 6, 20, tzinfo=timezone.utc),
            "home_score": 7.0,
            "away_score": 4.0,
            "rounds": [
                round_input(league.home_team_id, league.home_golfer_id),
                round_input(league.away_team_id, league.away_golfer_id),
            ],
        }
        | overrides
    )


def round_links(session: Session, match_id: int) -> list[MatchRoundLink]:
    return list(
        session.exec(
            select(MatchRoundLink).where(MatchRoundLink.match_id == match_id)
        ).all()
    )


# --- Matches -------------------------------------------------------------------


def new_match(league: League, **overrides) -> MatchCreate:
    return MatchCreate(
        **{
            "flight_id": league.flight_id,
            "week": 5,
            "home_team_id": league.home_team_id,
            "away_team_id": league.away_team_id,
        }
        | overrides
    )


def test_create_match_commits(league: League, session: Session):
    match = matches_service.create_match(session, new_match(league))
    session.rollback()
    assert session.get(Match, match.id).week == 5


@pytest.mark.parametrize(
    "overrides, error, detail",
    [
        ({"flight_id": 99999}, NotFoundError, "Unable to find flight with id: 99999"),
        ({"week": 11}, ValidationError, "week '11' for flight with '10' weeks"),
        ({"home_team_id": 99999}, NotFoundError, "home team with id: 99999"),
        ({"away_team_id": 99999}, NotFoundError, "away team with id: 99999"),
    ],
)
def test_create_match_rejected(
    league: League, session: Session, overrides: dict, error: type, detail: str
):
    with pytest.raises(error, match=detail):
        matches_service.create_match(session, new_match(league, **overrides))


def test_get_match_data(league: League, session: Session):
    assert matches_service.get_match_data(session, league.match_id).week == 3


def test_update_match_commits(open_match: Match, session: Session):
    matches_service.update_match(session, open_match.id, MatchUpdate(home_score=5.5))
    session.rollback()
    session.expire_all()
    assert session.get(Match, open_match.id).home_score == 5.5


def test_delete_match_commits(open_match: Match, session: Session):
    matches_service.delete_match(session, open_match.id)
    session.rollback()
    assert session.get(Match, open_match.id) is None


def test_unknown_match(session: Session):
    for call in (
        lambda: matches_service.get_match_data(session, 99999),
        lambda: matches_service.update_match(session, 99999, MatchUpdate()),
        lambda: matches_service.delete_match(session, 99999),
    ):
        with pytest.raises(NotFoundError, match="Match not found"):
            call()


# --- Rounds --------------------------------------------------------------------


def test_post_rounds_commits(league: League, open_match: Match, session: Session):
    data = matches_service.post_rounds(
        session, match_input(session, league, open_match)
    )
    # Computed from the rounds, all holes and the total tied; the submitted
    # 7.0 - 4.0 is ignored (#434)
    assert (data.home_score, data.away_score) == (2.5, 2.5)
    session.rollback()
    assert len(round_links(session, open_match.id)) == 2


@pytest.mark.parametrize(
    "overrides, error, detail",
    [
        ({"match_id": 99999}, NotFoundError, r"Match \(id=99999\) not found"),
        ({"week": 9}, ValidationError, r"\(week=9\) does not match"),
        ({"flight_id": 99999}, NotFoundError, r"Flight \(id=99999\) not found"),
    ],
)
def test_post_rounds_rejected(
    league: League,
    open_match: Match,
    session: Session,
    overrides: dict,
    error: type,
    detail: str,
):
    with pytest.raises(error, match=detail):
        matches_service.post_rounds(
            session, match_input(session, league, open_match, **overrides)
        )


def test_post_rounds_flight_not_the_matchs(
    league: League, open_match: Match, session: Session
):
    other = Flight(
        name="Other",
        year=2024,
        secretary="Sec",
        signup_start_date=datetime(2024, 3, 1, tzinfo=timezone.utc),
        signup_stop_date=datetime(2024, 4, 1, tzinfo=timezone.utc),
        start_date=datetime(2024, 5, 1, tzinfo=timezone.utc),
        weeks=18,
    )
    session.add(other)
    session.commit()
    with pytest.raises(
        ValidationError,
        match=rf"Match \(id={open_match.id}\) is not in flight \(id={other.id}\)",
    ):
        matches_service.post_rounds(
            session, match_input(session, league, open_match, flight_id=other.id)
        )
    session.rollback()
    assert round_links(session, open_match.id) == []


def test_post_rounds_team_not_in_match(
    league: League, open_match: Match, session: Session
):
    data = match_input(session, league, open_match)
    data.rounds[1].team_id = league.tournament_team_id
    with pytest.raises(
        ValidationError,
        match=rf"Team \(id={league.tournament_team_id}\) is not playing in match "
        rf"\(id={open_match.id}\)",
    ):
        matches_service.post_rounds(session, data)
    session.rollback()
    session.expire_all()
    assert round_links(session, open_match.id) == []
    assert session.get(Match, open_match.id).home_score is None


def test_post_rounds_locked_flight(league: League, open_match: Match, session: Session):
    flight = session.get(Flight, league.flight_id)
    flight.locked = True
    session.add(flight)
    session.commit()

    with pytest.raises(ConflictError, match="is locked"):
        matches_service.post_rounds(session, match_input(session, league, open_match))
    session.rollback()
    assert round_links(session, open_match.id) == []

    data = matches_service.post_rounds(
        session, match_input(session, league, open_match), allow_locked_flight=True
    )
    assert data.home_score == 2.5


def test_post_rounds_already_submitted(league: League, session: Session):
    match = session.get(Match, league.match_id)
    with pytest.raises(ConflictError, match="Rounds already submitted"):
        matches_service.post_rounds(session, match_input(session, league, match))


def test_post_rounds_missing_hole_saves_nothing(
    league: League, open_match: Match, session: Session
):
    data = match_input(session, league, open_match)
    data.rounds[1].holes.append(HoleResultInput(hole_id=99999, gross_score=4))
    with pytest.raises(NotFoundError, match=r"Hole \(id=99999\) not found"):
        matches_service.post_rounds(session, data)
    session.rollback()
    session.expire_all()
    assert round_links(session, open_match.id) == []
    assert session.get(Match, open_match.id).home_score is None


@pytest.mark.parametrize("year", [2021, 2024])
def test_post_rounds_scores_with_handicap_system_for_date_played(
    league: League, open_match: Match, session: Session, year: int
):
    for golfer_id in (league.home_golfer_id, league.away_golfer_id):
        set_playing_handicap(session, league.mens_tee_id, golfer_id, 2)
    data = match_input(session, league, open_match)
    data.date_played = datetime(year, 6, 20, tzinfo=timezone.utc)
    # The most strokes allowed (2 x par + 1 stroke) is over both systems' caps
    for round_input in data.rounds:
        round_input.golfer_playing_handicap = 2
        for hole_input in round_input.holes:
            hole_input.gross_score = 2 * session.get(Hole, hole_input.hole_id).par + 1

    matches_service.post_rounds(session, data)

    ahs = get_handicap_system_for_year(year)
    round_ids = [link.round_id for link in round_links(session, open_match.id)]
    hole_results = session.exec(
        select(HoleResult).where(HoleResult.round_id.in_(round_ids))
    ).all()
    assert len(hole_results) > 0
    for hole_result in hole_results:
        assert hole_result.adjusted_gross_score == (
            ahs.compute_hole_adjusted_gross_score(
                par=hole_result.hole.par,
                stroke_index=hole_result.hole.stroke_index,
                score=hole_result.gross_score,
                course_handicap=2,
            )
        )


def set_gross_scores(session: Session, round_input: RoundInput, by_number: dict):
    for hole_input in round_input.holes:
        hole_input.gross_score = by_number[session.get(Hole, hole_input.hole_id).number]


def test_post_rounds_computes_points_from_scores(
    league: League, open_match: Match, session: Session
):
    data = match_input(session, league, open_match, home_score=None, away_score=None)
    home_round, away_round = data.rounds
    # Equal handicaps, so no team strokes. Holes: home, tie, home. Total net
    # 10 vs 12: home.
    set_gross_scores(session, home_round, {1: 3, 2: 3, 3: 4})
    set_gross_scores(session, away_round, {1: 4, 2: 3, 3: 5})

    result = matches_service.post_rounds(session, data)

    assert (result.home_score, result.away_score) == (4.5, 0.5)
    session.rollback()
    match = session.get(Match, open_match.id)
    assert (match.home_score, match.away_score) == (4.5, 0.5)


def test_post_rounds_logs_submitted_points_that_differ(
    league: League, open_match: Match, session: Session
):
    messages: list[str] = []
    handler_id = logger.add(lambda m: messages.append(m.record["message"]))
    try:
        result = matches_service.post_rounds(
            session, match_input(session, league, open_match)
        )
    finally:
        logger.remove(handler_id)

    assert (result.home_score, result.away_score) == (2.5, 2.5)
    assert any(
        "submitted points 7.0-4.0 differ from computed 2.5-2.5" in m for m in messages
    )


def test_post_rounds_does_not_log_matching_submitted_points(
    league: League, open_match: Match, session: Session
):
    messages: list[str] = []
    handler_id = logger.add(lambda m: messages.append(m.record["message"]))
    try:
        matches_service.post_rounds(
            session,
            match_input(session, league, open_match, home_score=2.5, away_score=2.5),
        )
    finally:
        logger.remove(handler_id)

    assert not any("differ from computed" in m for m in messages)


@pytest.mark.parametrize(
    "gross_scores, detail",
    [
        # Playing handicap 4 gives a stroke on each hole: par 3 allows 1-7
        ({1: 4, 2: 8, 3: 5}, r"Home Golfer: hole 2 \(8, allowed 1-7\)"),
        (
            {1: 0, 2: 3, 3: 12},
            r"hole 1 \(0, allowed 1-9\), hole 3 \(12, allowed 1-11\)",
        ),
    ],
)
def test_post_rounds_rejects_scores_out_of_range(
    league: League,
    open_match: Match,
    session: Session,
    gross_scores: dict,
    detail: str,
):
    data = match_input(session, league, open_match)
    set_gross_scores(session, data.rounds[0], gross_scores)

    with pytest.raises(ValidationError, match=detail):
        matches_service.post_rounds(session, data)
    session.rollback()
    assert round_links(session, open_match.id) == []
    assert session.get(Match, open_match.id).home_score is None


def test_post_rounds_keeps_submitted_points_without_rounds_for_both_teams(
    league: League, open_match: Match, session: Session
):
    data = match_input(session, league, open_match)
    data.rounds = data.rounds[:1]  # only the home team's round

    result = matches_service.post_rounds(session, data)

    assert (result.home_score, result.away_score) == (7.0, 4.0)


def test_post_rounds_needs_points_without_rounds_for_both_teams(
    league: League, open_match: Match, session: Session
):
    data = match_input(session, league, open_match, home_score=None, away_score=None)
    data.rounds = data.rounds[:1]

    with pytest.raises(ValidationError, match="Cannot compute match points"):
        matches_service.post_rounds(session, data)
    session.rollback()
    assert round_links(session, open_match.id) == []


def test_post_rounds_computes_playing_handicaps(
    league: League, open_match: Match, session: Session
):
    data = match_input(session, league, open_match)
    data.rounds[0].golfer_playing_handicap = 9  # computed from the index: 4
    messages: list[str] = []
    handler_id = logger.add(lambda m: messages.append(m.record["message"]))
    try:
        result = matches_service.post_rounds(session, data)
    finally:
        logger.remove(handler_id)

    assert {r.golfer_playing_handicap for r in result.rounds} == {4}
    assert any(
        "submitted playing handicap 9 for 'Home Golfer' differs from computed 4" in m
        for m in messages
    )
    session.rollback()
    links = session.exec(
        select(RoundGolferLink).where(
            RoundGolferLink.round_id.in_(
                [link.round_id for link in round_links(session, open_match.id)]
            )
        )
    ).all()
    assert {link.playing_handicap for link in links} == {4}


def test_post_rounds_keeps_submitted_playing_handicap_without_index(
    league: League, open_match: Match, session: Session
):
    golfer = session.get(Golfer, league.away_golfer_id)
    golfer.handicap_index = None
    session.add(golfer)
    session.commit()
    data = match_input(session, league, open_match)
    data.rounds[1].golfer_playing_handicap = 6

    result = matches_service.post_rounds(session, data)

    away_round = next(r for r in result.rounds if r.team_id == league.away_team_id)
    assert away_round.golfer_playing_handicap == 6


# --- Results in the read model (#435) -------------------------------------------


def test_get_match_data_has_hole_results_and_winner(league: League, session: Session):
    data = matches_service.get_match_data(session, league.match_id)

    # The fixture's rounds: home 4 vs away 8 gives the away team a stroke on
    # each hole. Hole 1: 3 vs 4-1, tie. Hole 2: 3 vs 1-1, away. Hole 3: 7 vs 6-1.
    assert [r.winner for r in data.hole_results] == [
        MatchHoleWinner.TIE,
        MatchHoleWinner.AWAY,
        MatchHoleWinner.AWAY,
    ]
    assert [r.away_team_handicap_strokes for r in data.hole_results] == [1, 1, 1]
    assert [r.home_team_handicap_strokes for r in data.hole_results] == [0, 0, 0]
    # The winner comes from the stored points, 6.5 - 4.5
    assert data.winner == MatchHoleWinner.HOME
    assert data.winner_team_id == league.home_team_id


@pytest.mark.parametrize(
    "home_score, away_score, winner, winner_is_home",
    [
        (4.0, 7.0, MatchHoleWinner.AWAY, False),
        (5.5, 5.5, MatchHoleWinner.TIE, None),
        (None, None, None, None),
    ],
)
def test_get_match_data_winner(
    league: League,
    session: Session,
    home_score,
    away_score,
    winner,
    winner_is_home,
):
    match = session.get(Match, league.match_id)
    match.home_score, match.away_score = home_score, away_score
    session.add(match)
    session.commit()

    data = matches_service.get_match_data(session, league.match_id)

    assert data.winner == winner
    expected_team = {True: league.home_team_id, False: league.away_team_id}.get(
        winner_is_home
    )
    assert data.winner_team_id == expected_team


def test_get_match_data_without_rounds(open_match: Match, session: Session):
    data = matches_service.get_match_data(session, open_match.id)

    assert data.hole_results == []
    assert data.winner is None
    assert data.winner_team_id is None


def test_get_matches(league: League, open_match: Match, session: Session):
    data = matches_service.get_matches(
        session, team_id=league.home_team_id, offset=0, limit=100
    )

    assert data.num_matches == 2
    by_id = {m.match_id: m for m in data.matches}
    assert len(by_id[league.match_id].hole_results) == 3
    assert by_id[open_match.id].hole_results == []


def test_post_rounds_rejects_playing_handicap_override(
    league: League, open_match: Match, session: Session
):
    data = match_input(session, league, open_match)
    data.rounds[0].playing_handicap_override = 3
    with pytest.raises(ValidationError, match="can't be overridden for flight"):
        matches_service.post_rounds(session, data)
