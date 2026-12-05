from http import HTTPStatus

from fastapi import APIRouter, Depends, Query
from fastapi.exceptions import HTTPException
from sqlmodel import Session

from app.database import matches as db_matches
from app.dependencies import get_current_active_user, get_sql_db_session
from app.models.match import (
    MatchCreate,
    MatchData,
    MatchDataWithCount,
    MatchInput,
    MatchRead,
    MatchUpdate,
    MatchValidationRequest,
    MatchValidationResponse,
)
from app.models.responses import OkResponse
from app.models.user import User
from app.services import matches as matches_service
from app.utilities import scoring

router = APIRouter(prefix="/matches", tags=["Matches"])


@router.get("/", response_model=MatchDataWithCount)
def read_matches(
    *,
    session: Session = Depends(get_sql_db_session),
    team_id: int = Query(default=None, ge=0),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, le=100),
):
    # Process query parameters to limit results
    match_ids = db_matches.get_match_ids(
        session, team_id=team_id, offset=offset, limit=limit
    )

    # Return count of relevant matches from database and match data list
    return MatchDataWithCount(
        num_matches=len(match_ids),
        matches=db_matches.get_matches_by_ids(session=session, match_ids=match_ids),
    )


@router.post("/", response_model=MatchRead)
def create_match(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    match: MatchCreate,
):
    if not current_user.is_admin:
        raise HTTPException(
            status_code=HTTPStatus.UNAUTHORIZED,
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
            status_code=HTTPStatus.UNAUTHORIZED,
            detail=f"User '{current_user.name}' not authorized to update matches",
        )

    return matches_service.update_match(session, match_id, match)


@router.delete("/{match_id}", response_model=OkResponse)
def delete_match(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    match_id: int,
):
    if not current_user.is_admin:
        raise HTTPException(
            status_code=HTTPStatus.UNAUTHORIZED,
            detail=f"User '{current_user.name}' not authorized to delete matches",
        )

    matches_service.delete_match(session, match_id)
    return {"ok": True}


@router.post("/rounds", response_model=MatchData)
def post_match_rounds(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    match_input: MatchInput,
):
    if not (current_user.is_admin or current_user.edit_flights):
        raise HTTPException(
            status_code=HTTPStatus.UNAUTHORIZED,
            detail=f"User '{current_user.name}' not authorized to enter match scores",
        )
    # Admins may correct scores in a locked flight
    return matches_service.post_rounds(
        session, match_input, allow_locked_flight=bool(current_user.is_admin)
    )


# TODO: Add route to get hole-by-hole team handicaps


@router.post("/validate/", response_model=MatchValidationResponse)
def validate_match(*, match: MatchValidationRequest):
    return scoring.validate_match(match)
