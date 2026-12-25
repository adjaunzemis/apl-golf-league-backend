from sqlmodel import Session, select

from app.models.highlight import Highlight, HighlightKind, HighlightSource
from app.models.hole_result import HoleResult, HoleResultUpdate
from app.models.match import MatchUpdate
from app.services import highlights as highlights_service
from app.services import matches as matches_service
from app.services import rounds as rounds_service
from tests.league_fixture import League


def auto(session: Session, **where) -> list[Highlight]:
    session.expire_all()
    query = select(Highlight).where(Highlight.source == HighlightSource.AUTO)
    for column, value in where.items():
        query = query.where(getattr(Highlight, column) == value)
    return sorted(session.exec(query).all(), key=lambda h: (h.kind, h.round_id or 0))


def hole_result(session: Session, round_id: int, number: int) -> HoleResult:
    from app.models.hole import Hole

    return session.exec(
        select(HoleResult)
        .join(Hole, Hole.id == HoleResult.hole_id)
        .where(HoleResult.round_id == round_id, Hole.number == number)
    ).one()


def test_refresh_a_flight(league: League, seasons, session: Session):
    result = highlights_service.refresh_flight_highlights(session, league.flight_id)
    session.commit()
    highlights = auto(session, flight_id=league.flight_id)
    # The away golfer's ace, and the week's low gross and low net rounds
    assert {h.kind for h in highlights} == {
        HighlightKind.HOLE_IN_ONE,
        HighlightKind.LOW_GROSS_ROUND,
        HighlightKind.LOW_NET_ROUND,
    }
    ace = next(h for h in highlights if h.kind == HighlightKind.HOLE_IN_ONE)
    assert ace.golfer_id == league.away_golfer_id
    assert ace.team_id == league.away_team_id
    assert ace.match_id == league.match_id and ace.week == 3
    assert ace.details == {"hole": 2, "par": 3, "gross_score": 1}
    assert result.created == len(highlights)

    again = highlights_service.refresh_flight_highlights(session, league.flight_id)
    assert (again.created, again.updated, again.deleted) == (0, 0, 0)


def test_correcting_a_score_updates_highlights(league: League, seasons, session):
    highlights_service.refresh_flight_highlights(session, league.flight_id)
    session.commit()
    ace = hole_result(session, league.away_round_id, 2)
    rounds_service.update_hole_result(session, ace.id, HoleResultUpdate(gross_score=3))
    assert HighlightKind.HOLE_IN_ONE not in {h.kind for h in auto(session)}

    eagle = hole_result(session, league.home_round_id, 3)  # par 5
    rounds_service.update_hole_result(
        session, eagle.id, HoleResultUpdate(gross_score=3)
    )
    session.rollback()  # committed by the service
    assert HighlightKind.EAGLE in {h.kind for h in auto(session)}


def test_hidden_stays_hidden(league: League, seasons, session: Session):
    highlights_service.refresh_flight_highlights(session, league.flight_id)
    session.commit()
    ace = next(h for h in auto(session) if h.kind == HighlightKind.HOLE_IN_ONE)
    ace.hidden = True
    session.add(ace)
    session.commit()
    highlights_service.refresh_flight_highlights(session, league.flight_id)
    session.commit()
    assert session.get(Highlight, ace.id).hidden


def test_manual_highlights_are_kept(highlights, league: League, session: Session):
    highlights_service.refresh_flight_highlights(session, league.flight_id)
    session.commit()
    session.expire_all()
    assert session.get(Highlight, highlights["kudos"].id) is not None
    # The fixture's made-up eagle isn't one the rules give, so it goes
    assert session.get(Highlight, highlights["eagle"].id) is None


def test_an_unfinished_week_has_no_low_rounds(league: League, seasons, session):
    matches_service.create_match(
        session,
        _match_create(league, week=3),
    )
    highlights_service.refresh_flight_highlights(session, league.flight_id)
    session.commit()
    assert {h.kind for h in auto(session)} == {HighlightKind.HOLE_IN_ONE}


def test_points_set_by_hand_refresh_the_flight(league: League, seasons, session):
    other = matches_service.create_match(session, _match_create(league, week=3))
    matches_service.update_match(
        session, other.id, MatchUpdate(home_score=11, away_score=0)
    )
    # The forfeit finishes week 3, so its low rounds appear
    assert HighlightKind.LOW_GROSS_ROUND in {h.kind for h in auto(session)}


def test_deleting_a_round_refreshes(league: League, seasons, session: Session):
    highlights_service.refresh_flight_highlights(session, league.flight_id)
    session.commit()
    rounds_service.delete_round(session, league.away_round_id)
    kinds = {h.kind for h in auto(session)}
    assert HighlightKind.HOLE_IN_ONE not in kinds


def test_no_season_no_highlights(league: League, session: Session):
    result = highlights_service.refresh_flight_highlights(session, league.flight_id)
    assert result.created == 0
    assert auto(session) == []


def test_refresh_a_tournament(league: League, seasons, session: Session):
    eagle = hole_result(session, league.tournament_round_id, 3)  # par 5
    eagle.gross_score = 3
    session.add(eagle)
    session.commit()
    highlights_service.refresh_tournament_highlights(session, league.tournament_id)
    session.commit()
    (found,) = auto(session, tournament_id=league.tournament_id)
    assert found.kind == HighlightKind.EAGLE
    assert found.golfer_id == league.tournament_golfer_id
    assert found.team_id == league.tournament_team_id
    assert found.flight_id is None


def test_regenerate_a_season(league: League, seasons, session: Session):
    report = highlights_service.regenerate_season(session, 2024)
    assert report.year == 2024
    assert report.flights == 1 and report.tournaments == 1
    assert report.created == 3
    session.rollback()
    assert len(auto(session)) == 3


def test_regenerate_an_unknown_season(league: League, seasons, session: Session):
    import pytest

    from app.exceptions import NotFoundError

    with pytest.raises(NotFoundError, match="Season"):
        highlights_service.regenerate_season(session, 1999)


def _match_create(league: League, week: int):
    from app.models.match import MatchCreate

    return MatchCreate(
        flight_id=league.flight_id,
        week=week,
        home_team_id=league.away_team_id,
        away_team_id=league.home_team_id,
    )


# --- Playoff flights (#487) -----------------------------------------------------


def test_seeds_and_scores_refresh_playoff_highlights(
    league: League, seasons, session: Session
):
    """The fixture's match: home 6.5, away 4.5, with rounds posted."""
    from app.models.flight import Flight, FlightSeed
    from app.services import flights as flights_service

    session.get(Flight, league.flight_id).is_playoff = True
    session.commit()

    def playoff_kinds():
        return [
            (h.kind, h.team_id)
            for h in auto(session, flight_id=league.flight_id)
            if h.kind in (HighlightKind.UPSET, HighlightKind.CLOSE_WIN)
        ]

    flights_service.set_seeds(
        session,
        league.flight_id,
        [
            FlightSeed(team_id=league.home_team_id, seed=2),
            FlightSeed(team_id=league.away_team_id, seed=1),
        ],
    )
    assert playoff_kinds() == [(HighlightKind.UPSET, league.home_team_id)]

    flights_service.set_seeds(
        session,
        league.flight_id,
        [
            FlightSeed(team_id=league.home_team_id, seed=1),
            FlightSeed(team_id=league.away_team_id, seed=2),
        ],
    )
    assert playoff_kinds() == []  # an expected win, by 2 points

    matches_service.update_match(
        session, league.match_id, MatchUpdate(home_score=5.75, away_score=5.25)
    )
    assert playoff_kinds() == [(HighlightKind.CLOSE_WIN, league.home_team_id)]


def test_a_regular_flight_gets_no_playoff_highlights(
    league: League, seasons, session: Session
):
    matches_service.update_match(
        session, league.match_id, MatchUpdate(home_score=5.75, away_score=5.25)
    )
    assert HighlightKind.CLOSE_WIN not in {h.kind for h in auto(session)}
