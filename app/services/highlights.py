"""Officers' own highlights, and hiding automatic ones (#479)."""

from datetime import datetime, timezone

from sqlmodel import Session

from app.database import highlights as db_highlights
from app.exceptions import ConflictError, NotFoundError, ValidationError
from app.models.highlight import (
    Highlight,
    HighlightCreate,
    HighlightKind,
    HighlightRead,
    HighlightScope,
    HighlightSource,
    HighlightUpdate,
)
from app.models.user import User
from app.utilities.dates import LEAGUE_TIMEZONE


def can_edit(user: User, scope: HighlightScope) -> bool:
    """Admins may write any highlight; flight editors one in a flight, and
    tournament editors one in a tournament. League-wide, golfer-only and
    team-only highlights are admins' alone."""
    if user.is_admin:
        return True
    if scope.flight_id is not None:
        return bool(user.edit_flights)
    if scope.tournament_id is not None:
        return bool(user.edit_tournaments)
    return False


def _check_scope(session: Session, scope: HighlightScope) -> None:
    if scope.flight_id is not None and scope.tournament_id is not None:
        raise ValidationError("A highlight is in a flight or a tournament, not both")
    if not db_highlights.season_exists(session, scope.year):
        raise NotFoundError(f"Season (year={scope.year}) not found")
    missing = db_highlights.missing_references(
        session,
        {
            "golfer_id": scope.golfer_id,
            "team_id": scope.team_id,
            "flight_id": scope.flight_id,
            "tournament_id": scope.tournament_id,
            "match_id": scope.match_id,
            "round_id": scope.round_id,
        },
    )
    if missing:
        raise NotFoundError(f"{missing[0]} not found")
    if scope.flight_id is not None:
        flight_year = db_highlights.get_flight_year(session, scope.flight_id)
        if flight_year != scope.year:
            raise ValidationError(f"The flight is in {flight_year}, not {scope.year}")
    if scope.tournament_id is not None:
        tournament_year = db_highlights.get_tournament_year(
            session, scope.tournament_id
        )
        if tournament_year != scope.year:
            raise ValidationError(
                f"The tournament is in {tournament_year}, not {scope.year}"
            )


def _read(session: Session, highlight_id: int) -> HighlightRead:
    highlight = db_highlights.get_highlight_read(session, highlight_id)
    if highlight is None:
        raise NotFoundError(f"Highlight (id={highlight_id}) not found")
    return highlight


def get_highlight(session: Session, highlight_id: int) -> Highlight:
    highlight = db_highlights.get_highlight(session, highlight_id)
    if highlight is None:
        raise NotFoundError(f"Highlight (id={highlight_id}) not found")
    return highlight


def create_highlight(
    session: Session, new_highlight: HighlightCreate, user: User
) -> HighlightRead:
    """Adds an officer's highlight (kudos)."""
    _check_scope(session, new_highlight)
    now = datetime.now(timezone.utc)
    highlight = Highlight(
        **new_highlight.model_dump(exclude={"message", "occurred_on"}),
        kind=HighlightKind.KUDOS,
        source=HighlightSource.MANUAL,
        message=new_highlight.message,
        occurred_on=new_highlight.occurred_on or now.astimezone(LEAGUE_TIMEZONE).date(),
        details={},
        created_by_user_id=user.id,
        created_at=now,
        updated_at=now,
    )
    highlight = db_highlights.add_highlight(session, highlight)
    session.commit()
    return _read(session, highlight.id)


def update_highlight(
    session: Session, highlight_id: int, changes: HighlightUpdate
) -> HighlightRead:
    """Changes a manual highlight's message, or hides or shows any highlight.
    An automatic highlight's wording comes from its kind, so it has no message
    to change."""
    highlight = get_highlight(session, highlight_id)
    if changes.message is not None:
        if highlight.source != HighlightSource.MANUAL:
            raise ValidationError(
                "An automatic highlight has no message to change; hide it instead"
            )
        highlight.message = changes.message
    if changes.hidden is not None:
        highlight.hidden = changes.hidden
    highlight.updated_at = datetime.now(timezone.utc)
    db_highlights.add_highlight(session, highlight)
    session.commit()
    return _read(session, highlight_id)


def delete_highlight(session: Session, highlight_id: int) -> None:
    """Deletes a manual highlight. An automatic one would come back the next
    time scores are posted, so it's hidden instead."""
    highlight = get_highlight(session, highlight_id)
    if highlight.source != HighlightSource.MANUAL:
        raise ConflictError(
            "An automatic highlight can't be deleted, since posting scores adds "
            "it again; hide it instead"
        )
    db_highlights.delete_highlight(session, highlight)
    session.commit()
