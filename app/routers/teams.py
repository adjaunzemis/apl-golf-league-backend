from http import HTTPStatus

from fastapi import APIRouter, Depends, Query
from fastapi.exceptions import HTTPException
from sqlmodel import Session

from app.database import teams as db_teams
from app.dependencies import (
    get_current_active_user,
    get_optional_current_user,
    get_sql_db_session,
)
from app.models.composite import FlightTeamWithMatchData
from app.models.team import TeamRead, TeamSignupData
from app.models.user import User
from app.services import teams as teams_service

router = APIRouter(prefix="/teams", tags=["Teams"])


@router.get("/", response_model=list[TeamRead])
def read_teams(
    *,
    session: Session = Depends(get_sql_db_session),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, le=100),
):
    return db_teams.get_teams(session, offset=offset, limit=limit)


@router.get("/{team_id}", response_model=FlightTeamWithMatchData)
def read_team(*, session: Session = Depends(get_sql_db_session), team_id: int):
    return teams_service.get_flight_team(session, team_id)


@router.post("/", status_code=HTTPStatus.CREATED, response_model=TeamRead)
def create_team(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User | None = Depends(get_optional_current_user),
    team_data: TeamSignupData,
):
    # Anyone may sign up while sign-up is open; a login allows more (#378)
    return teams_service.create_team(session, team_data, current_user)


@router.put("/{team_id}", response_model=TeamRead)
def update_team(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User | None = Depends(get_optional_current_user),
    team_id: int,
    team_data: TeamSignupData,
):
    # Anyone may change a team while sign-up is open; a login allows more (#378)
    return teams_service.update_team(session, team_id, team_data, current_user)


@router.delete("/{team_id}", status_code=HTTPStatus.NO_CONTENT)
def delete_team(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    team_id: int,
) -> None:
    if not current_user.is_admin:
        raise HTTPException(
            status_code=HTTPStatus.FORBIDDEN, detail="User not allowed to delete teams"
        )

    teams_service.delete_team(session, team_id)
