from fastapi import APIRouter, Depends, Query
from fastapi.exceptions import HTTPException
from sqlmodel import Session

from app.database import officers as db_officers
from app.dependencies import get_current_active_user, get_sql_db_session
from app.models.officer import OfficerCreate, OfficerRead, OfficerUpdate
from app.models.responses import OkResponse
from app.models.user import User

router = APIRouter(prefix="/officers", tags=["Officers"])


@router.get("/", response_model=list[OfficerRead])
def read_officers(
    *,
    session: Session = Depends(get_sql_db_session),
    year: int = Query(default=None, ge=2000),
):
    return db_officers.get_officers(session, year=year)


@router.post("/", response_model=OfficerRead)
def create_officer(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    officer: OfficerCreate,
):
    officer_db = db_officers.create_officer(session, officer)
    session.commit()
    session.refresh(officer_db)
    return officer_db


@router.get("/{officer_id}", response_model=OfficerRead)
def read_officer(*, session: Session = Depends(get_sql_db_session), officer_id: int):
    officer_db = db_officers.get_officer(session, officer_id)
    if not officer_db:
        raise HTTPException(status_code=404, detail="Officer not found")
    return officer_db


@router.patch("/{officer_id}", response_model=OfficerRead)
def update_officer(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    officer_id: int,
    officer: OfficerUpdate,
):
    officer_db = db_officers.update_officer(session, officer_id, officer)
    if not officer_db:
        raise HTTPException(status_code=404, detail="Officer not found")
    session.commit()
    session.refresh(officer_db)
    return officer_db


@router.delete("/{officer_id}", response_model=OkResponse)
def delete_officer(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    officer_id: int,
):
    officer_db = db_officers.delete_officer(session, officer_id)
    if not officer_db:
        raise HTTPException(status_code=404, detail="Officer not found")
    session.commit()
    return {"ok": True}
