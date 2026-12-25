from sqlmodel import Session

from app.database import highlights as db_highlights
from app.models.highlight import Highlight
from tests.highlight_fixtures import make_highlight
from tests.league_fixture import League


def test_get_highlights_newest_first_with_names(highlights, league: League, session):
    found = db_highlights.get_highlights(session, flight_id=league.flight_id)
    assert [h.id for h in found] == [highlights["kudos"].id, highlights["eagle"].id]
    eagle = found[1]
    assert eagle.flight_name == "Test Flight"
    assert eagle.golfer_name is not None and eagle.team_name is not None
    assert eagle.details == {"hole": 3, "gross_score": 2, "par": 4}


def test_get_highlights_filters_combine(highlights, league: League, session):
    assert len(db_highlights.get_highlights(session, year=2024)) == 3
    assert len(db_highlights.get_highlights(session, year=2023)) == 0
    by_golfer = db_highlights.get_highlights(
        session, golfer_id=league.home_golfer_id, flight_id=league.flight_id
    )
    assert len(by_golfer) == 2
    assert db_highlights.get_highlights(session, golfer_id=league.away_golfer_id) == []


def test_get_highlights_limit(highlights, session):
    assert len(db_highlights.get_highlights(session, limit=1)) == 1


def test_hidden_highlights_only_on_request(highlights, session: Session):
    highlights["eagle"].hidden = True
    session.add(highlights["eagle"])
    session.commit()
    assert len(db_highlights.get_highlights(session)) == 2
    assert len(db_highlights.get_highlights(session, include_hidden=True)) == 3


def test_get_highlight_read(highlights, session):
    read = db_highlights.get_highlight_read(session, highlights["kudos"].id)
    assert read.message == "Thanks for running the beer cart"
    assert db_highlights.get_highlight_read(session, -1) is None
    assert db_highlights.get_highlight(session, -1) is None


def test_missing_references(league: League, session):
    assert (
        db_highlights.missing_references(
            session, {"golfer_id": league.home_golfer_id, "team_id": None}
        )
        == []
    )
    assert db_highlights.missing_references(session, {"round_id": -5}) == [
        "Round (id=-5)"
    ]


def test_years(league: League, seasons, session):
    assert db_highlights.season_exists(session, 2024)
    assert not db_highlights.season_exists(session, 1999)
    assert db_highlights.get_flight_year(session, league.flight_id) == 2024
    assert db_highlights.get_flight_year(session, -1) is None
    assert db_highlights.get_tournament_year(session, league.tournament_id) == 2024
    assert db_highlights.get_tournament_year(session, -1) is None


def test_add_and_delete_highlight(league: League, seasons, session: Session):
    added = db_highlights.add_highlight(session, make_highlight(league))
    assert added.id is not None
    db_highlights.delete_highlight(session, added)
    assert session.get(Highlight, added.id) is None


def test_deleting_a_round_deletes_its_highlights(highlights, league: League, session):
    from app.database import rounds as db_rounds

    eagle_id = highlights["eagle"].id
    db_rounds.delete_round(session, league.home_round_id)
    session.commit()
    session.expire_all()
    assert session.get(Highlight, eagle_id) is None
    assert session.get(Highlight, highlights["kudos"].id) is not None
