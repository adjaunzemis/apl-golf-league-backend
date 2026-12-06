from fastapi import APIRouter, Body, Depends, Path, status
from fastapi.exceptions import HTTPException
from sqlmodel import Session

from app.database import seasons as db_seasons
from app.dependencies import get_current_active_user, get_sql_db_session
from app.models.season import GolferSeasonStatistics, SeasonCreate, SeasonRead
from app.models.user import User
from app.services import seasons as seasons_service

router = APIRouter(prefix="/seasons", tags=["Seasons"])


@router.get("/", response_model=list[SeasonRead])
def get_seasons(
    *,
    session: Session = Depends(get_sql_db_session),
):
    return db_seasons.get_seasons(session)


@router.get("/{year}", response_model=SeasonRead)
def get_season_by_year(
    *,
    session: Session = Depends(get_sql_db_session),
    year: int = Path(..., description="Season year"),
):
    season_db = db_seasons.get_season_by_year(session, year)
    if season_db is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Season not found"
        )
    return season_db


@router.post("/", status_code=status.HTTP_201_CREATED, response_model=SeasonRead)
def create_season(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    new_season: SeasonCreate = Body(..., description="New season to add"),
):
    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient privileges to create season",
        )
    return seasons_service.create_season(session, new_season)


@router.get("/active/", response_model=SeasonRead)
def get_active_season(*, session: Session = Depends(get_sql_db_session)):
    season_db = db_seasons.get_active_season(session)
    if season_db is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Unable to find current active season",
        )
    return season_db


@router.patch("/active/{year}", response_model=SeasonRead)
def set_active_season(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    year: int = Path(..., description="Year of season to set active"),
):
    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient privileges to set active season",
        )
    return seasons_service.set_active_season(session, year)


@router.delete("/{year}", status_code=status.HTTP_204_NO_CONTENT)
def delete_season(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    year: int,
) -> None:
    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient privileges to delete season",
        )
    seasons_service.delete_season(session, year)


@router.get("/{year}/statistics", response_model=list[GolferSeasonStatistics])
def get_season_statistics(
    *,
    session: Session = Depends(get_sql_db_session),
    year: int,
):
    stats = seasons_service.compile_season_statistics(session=session, year=year)
    return list(stats.values())
