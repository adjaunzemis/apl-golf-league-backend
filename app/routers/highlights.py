from fastapi import APIRouter, Body, Depends, Path, Query, status
from fastapi.exceptions import HTTPException
from sqlmodel import Session

from app.database import highlights as db_highlights
from app.dependencies import (
    get_current_active_user,
    get_optional_current_user,
    get_sql_db_session,
)
from app.models.highlight import (
    HighlightCreate,
    HighlightRead,
    HighlightRegenerateReport,
    HighlightUpdate,
)
from app.models.user import User
from app.services import highlights as highlights_service

router = APIRouter(prefix="/highlights", tags=["Highlights"])


def _forbidden(action: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=f"Insufficient privileges to {action} this highlight",
    )


@router.get("/", response_model=list[HighlightRead])
def get_highlights(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User | None = Depends(get_optional_current_user),
    year: int | None = Query(default=None, description="Season"),
    golfer_id: int | None = Query(default=None),
    team_id: int | None = Query(default=None),
    flight_id: int | None = Query(default=None),
    tournament_id: int | None = Query(default=None),
    include_hidden: bool = Query(
        default=False, description="Also hidden ones (officers only)"
    ),
    limit: int | None = Query(default=None, ge=1, le=200),
):
    """Highlights matching every filter given, newest first."""
    if include_hidden and not (
        current_user
        and (
            current_user.is_admin
            or current_user.edit_flights
            or current_user.edit_tournaments
        )
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient privileges to see hidden highlights",
        )
    return db_highlights.get_highlights(
        session,
        year=year,
        golfer_id=golfer_id,
        team_id=team_id,
        flight_id=flight_id,
        tournament_id=tournament_id,
        include_hidden=include_hidden,
        limit=limit,
    )


@router.post("/", status_code=status.HTTP_201_CREATED, response_model=HighlightRead)
def create_highlight(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    new_highlight: HighlightCreate = Body(..., description="An officer's highlight"),
):
    if not highlights_service.can_edit(current_user, new_highlight):
        raise _forbidden("create")
    return highlights_service.create_highlight(session, new_highlight, current_user)


@router.patch("/{highlight_id}", response_model=HighlightRead)
def update_highlight(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    highlight_id: int = Path(..., description="Highlight to change"),
    changes: HighlightUpdate = Body(..., description="A new message, or hidden"),
):
    highlight = highlights_service.get_highlight(session, highlight_id)
    if not highlights_service.can_edit(current_user, highlight):
        raise _forbidden("change")
    return highlights_service.update_highlight(session, highlight_id, changes)


@router.delete("/{highlight_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_highlight(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    highlight_id: int = Path(..., description="Highlight to delete"),
):
    highlight = highlights_service.get_highlight(session, highlight_id)
    if not highlights_service.can_edit(current_user, highlight):
        raise _forbidden("delete")
    highlights_service.delete_highlight(session, highlight_id)


@router.post("/regenerate", response_model=HighlightRegenerateReport)
def regenerate_highlights(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    year: int = Query(..., description="Season to recalculate"),
):
    """Recalculates a season's automatic highlights, e.g. for seasons played
    before highlights were stored. Officers' own highlights are kept."""
    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient privileges to recalculate highlights",
        )
    return highlights_service.regenerate_season(session, year)
