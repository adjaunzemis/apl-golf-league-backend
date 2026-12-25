"""Highlights (#479): officers' own, hiding automatic ones, and keeping the
automatic ones up to date as scores are posted and corrected."""

from datetime import datetime, timezone

from loguru import logger
from sqlmodel import Session

from app.database import highlights as db_highlights
from app.exceptions import ConflictError, NotFoundError, ValidationError
from app.models.highlight import (
    Highlight,
    HighlightCreate,
    HighlightKind,
    HighlightRead,
    HighlightRefresh,
    HighlightRegenerateReport,
    HighlightScope,
    HighlightSource,
    HighlightUpdate,
    PlannedHighlight,
)
from app.models.user import User
from app.services import highlight_rules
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


# Automatic highlights: recalculated whenever a scope's scores change (#479)


def _sync(
    session: Session, planned: list[PlannedHighlight], existing: list[Highlight]
) -> HighlightRefresh:
    """Adds, updates and deletes a scope's automatic highlights to match the
    rules, by dedupe key. An admin's `hidden` stays as it is."""
    now = datetime.now(timezone.utc)
    by_key = {h.dedupe_key: h for h in existing}
    result = HighlightRefresh()
    for plan in planned:
        values = plan.model_dump(exclude={"dedupe_key"})
        current = by_key.pop(plan.dedupe_key, None)
        if current is None:
            db_highlights.add_highlight(
                session,
                Highlight(
                    **values,
                    source=HighlightSource.AUTO,
                    dedupe_key=plan.dedupe_key,
                    created_at=now,
                    updated_at=now,
                ),
            )
            result.created += 1
        elif any(getattr(current, key) != value for key, value in values.items()):
            for key, value in values.items():
                setattr(current, key, value)
            current.updated_at = now
            db_highlights.add_highlight(session, current)
            result.updated += 1
    for gone in by_key.values():
        db_highlights.delete_highlight(session, gone)
        result.deleted += 1
    return result


def _season_for(session: Session, year: int | None, scope: str) -> bool:
    if year is None:
        return False
    if not db_highlights.season_exists(session, year):
        logger.warning(f"No season {year} for {scope}: its highlights are skipped")
        return False
    return True


def refresh_flight_highlights(session: Session, flight_id: int) -> HighlightRefresh:
    """Recalculates a flight's automatic highlights. Part of the caller's unit
    of work: it flushes, and the caller commits."""
    year = db_highlights.get_flight_year(session, flight_id)
    if not _season_for(session, year, f"flight (id={flight_id})"):
        return HighlightRefresh()
    planned = highlight_rules.flight_highlights(
        db_highlights.get_flight_round_facts(session, flight_id),
        db_highlights.get_flight_match_facts(session, flight_id),
        year=year,
        flight_id=flight_id,
        playoff_weeks=db_highlights.get_playoff_weeks(session, flight_id),
    )
    existing = db_highlights.get_auto_highlights(session, flight_id=flight_id)
    return _sync(session, planned, existing)


def refresh_tournament_highlights(
    session: Session, tournament_id: int
) -> HighlightRefresh:
    """Recalculates a tournament's automatic highlights; the caller commits."""
    year = db_highlights.get_tournament_year(session, tournament_id)
    if not _season_for(session, year, f"tournament (id={tournament_id})"):
        return HighlightRefresh()
    planned = highlight_rules.tournament_highlights(
        db_highlights.get_tournament_round_facts(session, tournament_id),
        year=year,
        tournament_id=tournament_id,
    )
    existing = db_highlights.get_auto_highlights(session, tournament_id=tournament_id)
    return _sync(session, planned, existing)


def round_scopes(session: Session, round_id: int) -> tuple[list[int], list[int]]:
    """The flights and tournaments whose highlights a round's scores feed."""
    return db_highlights.get_round_scopes(session, round_id)


def refresh_scopes(
    session: Session, flight_ids: list[int], tournament_ids: list[int]
) -> HighlightRefresh:
    """Recalculates the given flights' and tournaments'; the caller commits."""
    result = HighlightRefresh()
    for flight_id in flight_ids:
        result = result.add(refresh_flight_highlights(session, flight_id))
    for tournament_id in tournament_ids:
        result = result.add(refresh_tournament_highlights(session, tournament_id))
    return result


def refresh_for_round(session: Session, round_id: int) -> HighlightRefresh:
    """After a round's scores change: recalculates its flight and tournament."""
    return refresh_scopes(session, *round_scopes(session, round_id))


def regenerate_season(session: Session, year: int) -> HighlightRegenerateReport:
    """Recalculates every flight's and tournament's automatic highlights in a
    season, e.g. for seasons played before highlights were stored."""
    if not db_highlights.season_exists(session, year):
        raise NotFoundError(f"Season (year={year}) not found")
    flight_ids = db_highlights.get_flight_ids(session, year)
    tournament_ids = db_highlights.get_tournament_ids(session, year)
    result = refresh_scopes(session, flight_ids, tournament_ids)
    session.commit()
    return HighlightRegenerateReport(
        **result.model_dump(),
        year=year,
        flights=len(flight_ids),
        tournaments=len(tournament_ids),
    )
