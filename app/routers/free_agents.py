from fastapi import APIRouter, Body, Depends, Query, status
from fastapi.exceptions import HTTPException
from sqlmodel import Session

from app.database import free_agents as db_free_agents
from app.dependencies import get_current_active_user, get_sql_db_session
from app.models.flight import (
    FlightFreeAgentCreate,
    FlightFreeAgentRead,
)
from app.models.tournament import (
    TournamentFreeAgentCreate,
    TournamentFreeAgentRead,
)
from app.models.user import User

router = APIRouter(prefix="/free-agents", tags=["Free Agents"])


@router.get("/flight/", response_model=list[FlightFreeAgentRead])
def get_flight_free_agents(
    *,
    session: Session = Depends(get_sql_db_session),
    flight_id: int | None = Query(None, description="Flight identifier"),
):
    return db_free_agents.get_flight_free_agents(session, flight_id=flight_id)


@router.post(
    "/flight/", status_code=status.HTTP_201_CREATED, response_model=FlightFreeAgentRead
)
def create_flight_free_agent(
    *,
    session: Session = Depends(get_sql_db_session),
    new_free_agent: FlightFreeAgentCreate = Body(
        ..., description="New free agent to add"
    ),
):
    free_agent_db = db_free_agents.create_flight_free_agent(
        session, new_free_agent=new_free_agent
    )
    if free_agent_db is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Unable to create free agent",
        )
    session.commit()
    session.refresh(free_agent_db)
    return free_agent_db


@router.delete("/flight/", status_code=status.HTTP_204_NO_CONTENT)
def delete_flight_free_agent(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    flight_id: int = Query(..., description="Flight identifier"),
    golfer_id: int = Query(..., description="Golfer identifier"),
) -> None:
    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient privileges to delete free agent",
        )
    free_agent_db = db_free_agents.delete_flight_free_agent(
        session, flight_id=flight_id, golfer_id=golfer_id
    )
    if free_agent_db is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Unable to delete free agent",
        )
    session.commit()


@router.get("/tournament/", response_model=list[TournamentFreeAgentRead])
def get_tournament_free_agents(
    *,
    session: Session = Depends(get_sql_db_session),
    tournament_id: int | None = Query(None, description="Tournament identifier"),
):
    return db_free_agents.get_tournament_free_agents(
        session, tournament_id=tournament_id
    )


@router.post(
    "/tournament/",
    status_code=status.HTTP_201_CREATED,
    response_model=TournamentFreeAgentRead,
)
def create_tournament_free_agent(
    *,
    session: Session = Depends(get_sql_db_session),
    new_free_agent: TournamentFreeAgentCreate = Body(
        ..., description="New free agent to add"
    ),
):
    free_agent_db = db_free_agents.create_tournament_free_agent(
        session, new_free_agent=new_free_agent
    )
    if free_agent_db is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Unable to create free agent",
        )
    session.commit()
    session.refresh(free_agent_db)
    return free_agent_db


@router.delete("/tournament/", status_code=status.HTTP_204_NO_CONTENT)
def delete_tournament_free_agent(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    tournament_id: int = Query(..., description="Tournament identifier"),
    golfer_id: int = Query(..., description="Golfer identifier"),
) -> None:
    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient privileges to delete free agent",
        )
    free_agent_db = db_free_agents.delete_tournament_free_agent(
        session, tournament_id=tournament_id, golfer_id=golfer_id
    )
    if free_agent_db is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Unable to delete free agent",
        )
    session.commit()
