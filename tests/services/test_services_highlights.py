from datetime import date

import pytest
from sqlmodel import Session

from app.exceptions import ConflictError, NotFoundError, ValidationError
from app.models.highlight import (
    Highlight,
    HighlightCreate,
    HighlightKind,
    HighlightScope,
    HighlightSource,
    HighlightUpdate,
)
from app.models.user import User
from app.services import highlights as highlights_service
from tests.league_fixture import League

ADMIN = User(id=None, username="admin", is_admin=True)


def kudos(league: League, **values) -> HighlightCreate:
    return HighlightCreate(
        year=2024,
        flight_id=league.flight_id,
        golfer_id=league.home_golfer_id,
        message="  Birdied the island green in the rain  ",
        **values,
    )


@pytest.mark.parametrize(
    ("user", "scope", "allowed"),
    [
        (User(username="a", is_admin=True), {}, True),
        (User(username="f", edit_flights=True), {"flight_id": 1}, True),
        (User(username="f", edit_flights=True), {"tournament_id": 1}, False),
        (User(username="t", edit_tournaments=True), {"tournament_id": 1}, True),
        (User(username="t", edit_tournaments=True), {"flight_id": 1}, False),
        (User(username="f", edit_flights=True), {"golfer_id": 1}, False),
        (User(username="f", edit_flights=True), {}, False),
        (User(username="u"), {"flight_id": 1}, False),
    ],
)
def test_can_edit(user: User, scope: dict, allowed: bool):
    assert (
        highlights_service.can_edit(user, HighlightScope(year=2024, **scope)) is allowed
    )


def test_create_highlight_commits(league: League, seasons, session: Session):
    created = highlights_service.create_highlight(session, kudos(league), ADMIN)
    session.rollback()
    stored = session.get(Highlight, created.id)
    assert stored is not None
    assert stored.kind == HighlightKind.KUDOS
    assert stored.source == HighlightSource.MANUAL
    assert stored.message == "Birdied the island green in the rain"  # trimmed
    assert stored.dedupe_key is None
    assert created.flight_name == "Test Flight"
    assert isinstance(created.occurred_on, date)


def test_create_league_wide_highlight(league: League, seasons, session: Session):
    created = highlights_service.create_highlight(
        session,
        HighlightCreate(year=2024, message="Thanks to everyone who came out"),
        ADMIN,
    )
    assert created.flight_id is None and created.golfer_id is None


def test_create_highlight_keeps_the_date_given(league: League, seasons, session):
    created = highlights_service.create_highlight(
        session, kudos(league, occurred_on=date(2024, 6, 3)), ADMIN
    )
    assert created.occurred_on == date(2024, 6, 3)


def test_create_highlight_in_a_flight_and_a_tournament(
    league: League, seasons, session
):
    with pytest.raises(ValidationError, match="not both"):
        highlights_service.create_highlight(
            session, kudos(league, tournament_id=league.tournament_id), ADMIN
        )


def test_create_highlight_for_an_unknown_season(league: League, seasons, session):
    with pytest.raises(NotFoundError, match="Season"):
        highlights_service.create_highlight(
            session, HighlightCreate(year=1999, message="Hi"), ADMIN
        )


def test_create_highlight_for_an_unknown_golfer(league: League, seasons, session):
    with pytest.raises(NotFoundError, match=r"Golfer \(id=-4\) not found"):
        highlights_service.create_highlight(
            session, HighlightCreate(year=2024, golfer_id=-4, message="Hi"), ADMIN
        )


def test_create_highlight_in_another_seasons_flight(league: League, seasons, session):
    with pytest.raises(ValidationError, match="The flight is in 2024, not 2023"):
        highlights_service.create_highlight(
            session,
            HighlightCreate(year=2023, flight_id=league.flight_id, message="Hi"),
            ADMIN,
        )
    with pytest.raises(ValidationError, match="The tournament is in 2024, not 2023"):
        highlights_service.create_highlight(
            session,
            HighlightCreate(
                year=2023, tournament_id=league.tournament_id, message="Hi"
            ),
            ADMIN,
        )


def test_create_highlight_needs_a_message():
    with pytest.raises(ValueError, match="Write a message"):
        HighlightCreate(year=2024, message="   ")
    with pytest.raises(ValueError):
        HighlightCreate(year=2024, message="x" * 501)


def test_hide_an_automatic_highlight_commits(highlights, session: Session):
    eagle_id = highlights["eagle"].id
    updated = highlights_service.update_highlight(
        session, eagle_id, HighlightUpdate(hidden=True)
    )
    assert updated.hidden
    session.rollback()
    assert session.get(Highlight, eagle_id).hidden


def test_change_a_manual_highlights_message(highlights, session: Session):
    updated = highlights_service.update_highlight(
        session, highlights["kudos"].id, HighlightUpdate(message="Thanks, Sam")
    )
    assert updated.message == "Thanks, Sam"


def test_an_automatic_highlight_has_no_message(highlights, session: Session):
    with pytest.raises(ValidationError, match="hide it instead"):
        highlights_service.update_highlight(
            session, highlights["eagle"].id, HighlightUpdate(message="Nice")
        )


def test_update_an_unknown_highlight(highlights, session: Session):
    with pytest.raises(NotFoundError, match="Highlight"):
        highlights_service.update_highlight(session, -1, HighlightUpdate(hidden=True))


def test_delete_a_manual_highlight_commits(highlights, session: Session):
    kudos_id = highlights["kudos"].id
    highlights_service.delete_highlight(session, kudos_id)
    session.rollback()
    assert session.get(Highlight, kudos_id) is None


def test_an_automatic_highlight_is_hidden_not_deleted(highlights, session: Session):
    with pytest.raises(ConflictError, match="hide it instead"):
        highlights_service.delete_highlight(session, highlights["eagle"].id)


def test_delete_an_unknown_highlight(highlights, session: Session):
    with pytest.raises(NotFoundError):
        highlights_service.delete_highlight(session, -1)
