import json
from http import HTTPStatus

from fastapi import APIRouter, Depends, Path, Query, status
from fastapi.exceptions import HTTPException
from loguru import logger
from pydantic import field_validator
from sqlmodel import Session

from app.database import flights as db_flights
from app.dependencies import get_current_active_user, get_sql_db_session
from app.models.base import APLGLBaseModel
from app.models.composite import FlightData
from app.models.division import FlightDivision
from app.models.flight import (
    FlightCreate,
    FlightFreeAgentGolfer,
    FlightGolfer,
    FlightInfo,
    FlightRead,
    FlightSeed,
    FlightStandings,
    FlightStatistics,
    FlightTeam,
)
from app.models.match import MatchSummary
from app.models.team import TeamRead
from app.models.user import User
from app.services import flights as flights_service

router = APIRouter(prefix="/flights", tags=["Flights"])


def ensure_flight_exists(session: Session, flight_id: int) -> None:
    """Raises 404 when the flight doesn't exist."""
    if db_flights.get_by_id(session, flight_id) is None:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail="Flight not found")


@router.get("/", response_model=list[FlightInfo])
def read_flights(
    *,
    session: Session = Depends(get_sql_db_session),
    year: int = Query(default=None, ge=2000),
):
    flight_ids = db_flights.get_ids(session=session, year=year)
    infos = [
        db_flights.get_info(session=session, flight_id=flight_id)
        for flight_id in flight_ids
    ]
    return sorted(infos, key=lambda info: info.name)


@router.get("/{flight_id}", response_model=FlightData)
def read_flight(*, session: Session = Depends(get_sql_db_session), flight_id: int):
    return flights_service.get_flight_data(session, flight_id)


@router.post("/", status_code=HTTPStatus.CREATED, response_model=FlightRead)
def create_flight(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    flight: FlightCreate,
):
    if not current_user.is_admin:
        raise HTTPException(
            status_code=HTTPStatus.FORBIDDEN,
            detail="User not authorized to create flights",
        )

    return flights_service.create_flight(session, flight)


@router.put("/{flight_id}", response_model=FlightRead)
def update_flight(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    flight_id: int,
    flight: FlightCreate,
):
    if not (current_user.edit_flights or current_user.is_admin):
        raise HTTPException(
            status_code=HTTPStatus.FORBIDDEN,
            detail="User not authorized to update flights",
        )

    return flights_service.update_flight(session, flight_id, flight)


@router.delete("/{flight_id}", status_code=HTTPStatus.NO_CONTENT)
def delete_flight(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    flight_id: int,
) -> None:
    if not current_user.is_admin:
        raise HTTPException(
            status_code=HTTPStatus.FORBIDDEN,
            detail="User not authorized to delete flights",
        )
    flights_service.delete_flight(session, flight_id)


@router.get("/info/{flight_id}", response_model=FlightInfo)
def get_info(
    *,
    session: Session = Depends(get_sql_db_session),
    flight_id: int = Path(..., description="Flight identifier"),
):
    ensure_flight_exists(session, flight_id)
    return db_flights.get_info(session=session, flight_id=flight_id)


@router.get("/divisions/{flight_id}", response_model=list[FlightDivision])
def get_divisions(
    *,
    session: Session = Depends(get_sql_db_session),
    flight_id: int = Path(..., description="Flight identifier"),
):
    return db_flights.get_divisions(session=session, flight_id=flight_id)


@router.get("/teams/{flight_id}", response_model=list[FlightTeam])
def get_teams(
    *,
    session: Session = Depends(get_sql_db_session),
    flight_id: int = Path(..., description="Flight identifier"),
):
    return db_flights.get_teams(session=session, flight_id=flight_id)


@router.put("/seeds/{flight_id}", response_model=list[FlightTeam])
def set_seeds(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    flight_id: int = Path(..., description="Flight identifier"),
    seeds: list[FlightSeed],
):
    """Replaces a playoff flight's seeds; a team left out of the list gets none."""
    if not (current_user.edit_flights or current_user.is_admin):
        raise HTTPException(
            status_code=HTTPStatus.FORBIDDEN,
            detail="User not authorized to set seeds",
        )
    return flights_service.set_seeds(session, flight_id, seeds)


@router.get("/substitutes/{flight_id}", response_model=list[FlightGolfer])
def get_substitutes(
    *,
    session: Session = Depends(get_sql_db_session),
    flight_id: int = Path(..., description="Flight identifier"),
):
    return db_flights.get_substitutes(session=session, flight_id=flight_id)


@router.get("/free-agents/{flight_id}", response_model=list[FlightFreeAgentGolfer])
def get_free_agents(
    *,
    session: Session = Depends(get_sql_db_session),
    flight_id: int = Path(..., description="Flight identifier"),
):
    return db_flights.get_free_agents(session=session, flight_id=flight_id)


@router.get("/matches/{flight_id}", response_model=list[MatchSummary])
def get_matches(
    *,
    session: Session = Depends(get_sql_db_session),
    flight_id: int = Path(..., description="Flight identifier"),
):
    ensure_flight_exists(session, flight_id)
    return db_flights.get_match_summaries(session=session, flight_id=flight_id)


@router.get("/standings/{flight_id}", response_model=FlightStandings)
def get_standings(
    *,
    session: Session = Depends(get_sql_db_session),
    flight_id: int = Path(..., description="Flight identifier"),
):
    ensure_flight_exists(session, flight_id)
    return db_flights.get_standings(session=session, flight_id=flight_id)


@router.get("/statistics/{flight_id}", response_model=FlightStatistics)
def get_statistics(
    *,
    session: Session = Depends(get_sql_db_session),
    flight_id: int = Path(..., description="Flight identifier"),
):
    ensure_flight_exists(session, flight_id)
    return flights_service.get_statistics(session, flight_id)


class MoveTeamRequest(APLGLBaseModel):
    team_id: int
    flight_id: int


@router.patch("/move-team", response_model=TeamRead)
def move_team(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    request: MoveTeamRequest,
):
    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User not authorized to move teams between flights",
        )

    return flights_service.move_team(session, request.team_id, request.flight_id)


def parse_bye_weeks_by_team(value: str) -> dict[int, int]:
    """Parses a JSON object of team id -> requested bye week, e.g. '{"12": 3}'."""
    try:
        requests = json.loads(value)
        if not isinstance(requests, dict):
            raise ValueError
        return {int(team): int(week) for team, week in requests.items()}
    except (ValueError, TypeError) as e:
        raise ValueError(
            "bye_weeks_by_team must be a JSON object of team id to week number, "
            'e.g. {"12": 3}'
        ) from e


class InitializeScheduleRequest(APLGLBaseModel):
    flight_id: int
    bye_weeks_by_team: str | None = None
    dry_run: bool = False
    force: bool = False

    @field_validator("bye_weeks_by_team")
    @classmethod
    def check_bye_weeks_by_team(cls, value: str | None) -> str | None:
        if value is not None:
            parse_bye_weeks_by_team(value)
        return value


@router.post("/initialize-schedule", response_model=list[list[int | None]])
def initialize_schedule(
    request: InitializeScheduleRequest,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
):
    if not (current_user.edit_flights or current_user.is_admin):
        raise HTTPException(
            status_code=HTTPStatus.FORBIDDEN,
            detail="User not authorized to initialize flight schedules",
        )

    bye_week_requests = (
        None
        if request.bye_weeks_by_team is None
        else parse_bye_weeks_by_team(request.bye_weeks_by_team)
    )

    logger.info(
        f"Initializing matches {'(dry-run)' if request.dry_run else ''} for flight id={request.flight_id}"
    )

    return flights_service.initialize_schedule(
        session,
        flight_id=request.flight_id,
        bye_weeks_by_team=bye_week_requests,
        dry_run=request.dry_run,
        force=request.force,
    )
