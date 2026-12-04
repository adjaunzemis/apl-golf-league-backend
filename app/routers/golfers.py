from datetime import datetime
from http import HTTPStatus

from fastapi import APIRouter, Depends, Query
from fastapi.exceptions import HTTPException
from sqlmodel import Session

from app.database import golfers as db_golfers
from app.dependencies import get_current_active_user, get_sql_db_session
from app.models.composite import GolferData, GolferDataWithCount, GolferTeamData
from app.models.golfer import (
    GolferCreate,
    GolferRead,
    GolferStatistics,
    GolferUpdate,
)
from app.models.responses import OkResponse
from app.models.user import User
from app.services import golfers as golfers_service
from app.utilities.dates import default_handicap_window

router = APIRouter(prefix="/golfers", tags=["Golfers"])


@router.get("/", response_model=GolferDataWithCount)
def read_golfers(
    *,
    session: Session = Depends(get_sql_db_session),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, le=100),
):
    # TODO: Process query parameters to further limit golfer results returned from database
    golfer_ids = db_golfers.get_ids(session=session, offset=offset, limit=limit)
    min_date, max_date = default_handicap_window()
    # Return count of relevant golfers from database and golfer data list
    return GolferDataWithCount(
        num_golfers=len(golfer_ids),
        golfers=db_golfers.get_golfers(
            session=session,
            golfer_ids=golfer_ids,
            min_date=min_date,
            max_date=max_date,
        ),
    )


@router.get("/info", response_model=list[GolferRead])
def read_all_golfers(*, session: Session = Depends(get_sql_db_session)):
    return db_golfers.get_all(session=session)


@router.post("/", response_model=GolferRead)
def create_golfer(
    *, session: Session = Depends(get_sql_db_session), golfer: GolferCreate
):
    return golfers_service.create_golfer(session=session, golfer=golfer)


@router.get("/{golfer_id}", response_model=GolferData)
def read_golfer(
    *,
    session: Session = Depends(get_sql_db_session),
    golfer_id: int,
    min_date: datetime | None = Query(
        default=None, description="Defaults to January 1 two years ago (UTC)"
    ),
    max_date: datetime | None = Query(
        default=None, description="Defaults to midnight tomorrow (UTC)"
    ),
):
    default_min_date, default_max_date = default_handicap_window()
    min_date = min_date or default_min_date
    max_date = max_date or default_max_date
    golfer_db = db_golfers.get_golfers(
        session=session,
        golfer_ids=[
            golfer_id,
        ],
        min_date=min_date,
        max_date=max_date,
        include_scoring_record=True,
        use_legacy_handicapping=False,
    )
    if (not golfer_db) or (len(golfer_db) == 0):
        raise HTTPException(status_code=404, detail="Golfer not found")
    return golfer_db[0]


@router.patch("/{golfer_id}", response_model=GolferRead)
def update_golfer(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    golfer_id: int,
    golfer: GolferUpdate,
):
    if not current_user.is_admin:
        raise HTTPException(
            status_code=HTTPStatus.UNAUTHORIZED,
            detail="User not authorized to update golfers",
        )

    return golfers_service.update_golfer(
        session=session, golfer_id=golfer_id, golfer_update=golfer
    )


@router.delete("/{golfer_id}", response_model=OkResponse)
def delete_golfer(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    golfer_id: int,
):
    if not current_user.is_admin:
        raise HTTPException(
            status_code=HTTPStatus.UNAUTHORIZED,
            detail="User not authorized to delete golfers",
        )

    golfers_service.delete_golfer(session=session, golfer_id=golfer_id)
    return {"ok": True}


@router.get("/{golfer_id}/teams", response_model=list[GolferTeamData])
def read_golfer_team_data(
    *,
    session: Session = Depends(get_sql_db_session),
    golfer_id: int,
    year: int | None = Query(default=None),
):
    return db_golfers.get_golfer_team_data(
        session=session, golfer_ids=(golfer_id,), year=year
    )


@router.get("/{golfer_id}/statistics", response_model=GolferStatistics)
def get_statistics(
    *,
    session: Session = Depends(get_sql_db_session),
    golfer_id: int,
    year: int | None = Query(default=None),
):
    stats = db_golfers.get_statistics(session=session, golfer_id=golfer_id, year=year)
    if stats is None:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail="Golfer not found")
    return stats
