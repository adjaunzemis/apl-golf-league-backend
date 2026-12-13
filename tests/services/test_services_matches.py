from datetime import datetime, timezone

import pytest
from sqlmodel import Session, select

from app.exceptions import ConflictError, NotFoundError, ValidationError
from app.models.flight import Flight
from app.models.hole import Hole
from app.models.hole_result import HoleResult
from app.models.match import Match, MatchCreate, MatchInput, MatchUpdate
from app.models.match_round_link import MatchRoundLink
from app.models.round import HoleResultInput, RoundInput
from app.services import matches as matches_service
from app.utilities.handicap_systems import get_handicap_system_for_year
from tests.league_fixture import League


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
    assert (data.home_score, data.away_score) == (7.0, 4.0)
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
    assert data.home_score == 7.0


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
    data = match_input(session, league, open_match)
    data.date_played = datetime(year, 6, 20, tzinfo=timezone.utc)
    for round_input in data.rounds:
        round_input.golfer_playing_handicap = 2
        for hole_input in round_input.holes:
            hole_input.gross_score = 9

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
                score=9,
                course_handicap=2,
            )
        )
