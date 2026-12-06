from fastapi import APIRouter, Body, Depends, Query, status
from fastapi.exceptions import HTTPException
from sqlmodel import Session

from app.database import substitutes as db_substitutes
from app.dependencies import get_current_active_user, get_sql_db_session
from app.models.substitute import SubstituteCreate, SubstituteRead
from app.models.user import User

router = APIRouter(prefix="/substitutes", tags=["Substitutes"])


@router.get("/", response_model=list[SubstituteRead])
def get_substitutes(
    *,
    session: Session = Depends(get_sql_db_session),
    flight_id: int | None = Query(None, description="Flight identifier"),
):
    return db_substitutes.get_substitutes(session, flight_id=flight_id)


@router.post("/", status_code=status.HTTP_201_CREATED, response_model=SubstituteRead)
def create_substitute(
    *,
    session: Session = Depends(get_sql_db_session),
    new_substitute: SubstituteCreate = Body(..., description="New substitute to add"),
):
    substitute_db = db_substitutes.create_substitute(
        session, new_substitute=new_substitute
    )
    if substitute_db is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Unable to create substitute",
        )
    session.commit()
    session.refresh(substitute_db)
    return substitute_db


@router.delete("/", status_code=status.HTTP_204_NO_CONTENT)
def delete_substitute(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    flight_id: int = Query(..., description="Flight identifier"),
    golfer_id: int = Query(..., description="Golfer identifier"),
) -> None:
    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient privileges to delete substitute",
        )
    substitute_db = db_substitutes.delete_substitute(
        session, flight_id=flight_id, golfer_id=golfer_id
    )
    if substitute_db is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Unable to delete substitute",
        )
    session.commit()
