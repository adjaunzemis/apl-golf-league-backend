from datetime import datetime
from http import HTTPStatus

from fastapi import APIRouter, Depends, Query
from fastapi.exceptions import HTTPException
from sqlmodel import Session

from app.dependencies import get_current_active_user, get_sql_db_session
from app.models.match import (
    MatchCreate,
    MatchData,
    MatchDataWithCount,
    MatchInput,
    MatchPreview,
    MatchPreviewInput,
    MatchRead,
    MatchScorecard,
    MatchUpdate,
    MatchValidationRequest,
    MatchValidationResponse,
)
from app.models.user import User
from app.services import matches as matches_service
from app.services import scoring as scoring_service
from app.utilities.dates import utc_now

router = APIRouter(prefix="/matches", tags=["Matches"])


@router.get("/", response_model=MatchDataWithCount)
def read_matches(
    *,
    session: Session = Depends(get_sql_db_session),
    team_id: int = Query(default=None, ge=0),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, le=100),
):
    return matches_service.get_matches(
        session, team_id=team_id, offset=offset, limit=limit
    )


@router.post("/", status_code=HTTPStatus.CREATED, response_model=MatchRead)
def create_match(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    match: MatchCreate,
):
    if not current_user.is_admin:
        raise HTTPException(
            status_code=HTTPStatus.FORBIDDEN,
            detail=f"User '{current_user.name}' not authorized to create matches",
        )

    return matches_service.create_match(session, match)


@router.get("/{match_id}", response_model=MatchData)
def read_match(*, session: Session = Depends(get_sql_db_session), match_id: int):
    return matches_service.get_match_data(session, match_id)


@router.patch("/{match_id}", response_model=MatchRead)
def update_match(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    match_id: int,
    match: MatchUpdate,
):
    if not current_user.is_admin:
        raise HTTPException(
            status_code=HTTPStatus.FORBIDDEN,
            detail=f"User '{current_user.name}' not authorized to update matches",
        )

    return matches_service.update_match(session, match_id, match)


@router.delete("/{match_id}", status_code=HTTPStatus.NO_CONTENT)
def delete_match(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    match_id: int,
) -> None:
    if not current_user.is_admin:
        raise HTTPException(
            status_code=HTTPStatus.FORBIDDEN,
            detail=f"User '{current_user.name}' not authorized to delete matches",
        )

    matches_service.delete_match(session, match_id)


@router.post("/rounds", response_model=MatchData)
def post_match_rounds(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    match_input: MatchInput,
):
    if not (current_user.is_admin or current_user.edit_flights):
        raise HTTPException(
            status_code=HTTPStatus.FORBIDDEN,
            detail=f"User '{current_user.name}' not authorized to enter match scores",
        )
    # Admins may correct scores in a locked flight
    return matches_service.post_rounds(
        session, match_input, allow_locked_flight=bool(current_user.is_admin)
    )


@router.get("/{match_id}/scorecard", response_model=MatchScorecard)
def read_match_scorecard(
    *,
    session: Session = Depends(get_sql_db_session),
    match_id: int,
    track_id: int,
    date_played: datetime | None = None,
):
    """A blank scorecard for the match: golfers, default tees, playing
    handicaps and strokes per hole. date_played defaults to now."""
    return matches_service.get_match_scorecard(
        session, match_id, track_id, date_played or utc_now()
    )


@router.post("/preview", response_model=MatchPreview)
def preview_rounds(
    *,
    session: Session = Depends(get_sql_db_session),
    preview_input: MatchPreviewInput,
):
    """What these rounds would give as a match between the two teams, without
    a match or saving anything: for a printed blank scorecard."""
    return matches_service.preview_rounds(session, preview_input)


@router.post("/{match_id}/preview", response_model=MatchPreview)
def preview_match(
    *,
    session: Session = Depends(get_sql_db_session),
    match_id: int,
    match_input: MatchInput,
):
    """What posting these rounds would give, without saving them."""
    return matches_service.preview_match(session, match_id, match_input)


@router.post("/validate/", response_model=MatchValidationResponse)
def validate_match(*, match: MatchValidationRequest):
    return scoring_service.validate_match(match)
