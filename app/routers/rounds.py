from fastapi import APIRouter, Depends, Query, status
from sqlmodel import Session

from app.database import rounds as db_rounds
from app.dependencies import get_current_active_user, get_sql_db_session
from app.models.hole_result import (
    HoleResultCreate,
    HoleResultRead,
    HoleResultReadWithHole,
    HoleResultUpdate,
)
from app.models.round import (
    RoundCreate,
    RoundRead,
    RoundReadWithData,
    RoundResults,
    RoundSubmissionRequest,
    RoundSubmissionResponse,
    RoundUpdate,
    RoundValidationRequest,
    RoundValidationResponse,
)
from app.models.user import User
from app.services import rounds as rounds_service
from app.utilities import scoring

router = APIRouter(prefix="/rounds", tags=["Rounds"])


@router.get("/", response_model=list[RoundResults])
def read_rounds(
    *,
    session: Session = Depends(get_sql_db_session),
    golfer_id: int | None = Query(default=None, ge=0),
    year: int | None = Query(default=None, ge=2000),
):
    return rounds_service.get_rounds(session, golfer_id=golfer_id, year=year)


@router.post("/", status_code=status.HTTP_201_CREATED, response_model=RoundRead)
def create_round(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    round: RoundCreate,
):
    return rounds_service.create_round(session, round)


@router.get("/{round_id}", response_model=RoundReadWithData)
def read_round(*, session: Session = Depends(get_sql_db_session), round_id: int):
    return rounds_service.get_round(session, round_id)


@router.patch("/{round_id}", response_model=RoundRead)
def update_round(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    round_id: int,
    round: RoundUpdate,
):
    return rounds_service.update_round(session, round_id, round)


@router.delete("/{round_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_round(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    round_id: int,
) -> None:
    rounds_service.delete_round(session, round_id)


@router.get("/hole_results/", response_model=list[HoleResultRead])
def read_hole_results(
    *,
    session: Session = Depends(get_sql_db_session),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, le=100),
):
    return db_rounds.get_hole_results(session, offset=offset, limit=limit)


@router.post(
    "/hole_results/", status_code=status.HTTP_201_CREATED, response_model=HoleResultRead
)
def create_hole_result(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    hole_result: HoleResultCreate,
):
    return rounds_service.create_hole_result(session, hole_result)


@router.get("/hole_results/{hole_result_id}", response_model=HoleResultReadWithHole)
def read_hole_result(
    *, session: Session = Depends(get_sql_db_session), hole_result_id: int
):
    return rounds_service.get_hole_result(session, hole_result_id)


@router.patch("/hole_results/{hole_result_id}", response_model=HoleResultRead)
def update_hole_result(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    hole_result_id: int,
    hole_result: HoleResultUpdate,
):
    return rounds_service.update_hole_result(session, hole_result_id, hole_result)


@router.delete("/hole_results/{hole_result_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_hole_result(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    hole_result_id: int,
) -> None:
    rounds_service.delete_hole_result(session, hole_result_id)


@router.post("/validate/", response_model=RoundValidationResponse)
def validate_round(*, round: RoundValidationRequest):
    return scoring.validate_round(round)


@router.post("/submit/", response_model=RoundSubmissionResponse)
def submit_round(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    round: RoundSubmissionRequest,
):
    return rounds_service.submit_round(session, round)


@router.patch("/golfer/", response_model=RoundReadWithData)
def update_round_golfer_link(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    round_id: int = Query(..., description="Round to update"),
    golfer_id: int = Query(..., description="Updated golfer to link to round"),
):
    return rounds_service.replace_round_golfer(session, round_id, golfer_id)


@router.patch("/playing-handicap/", response_model=RoundReadWithData)
def update_round_golfer_playing_handicap(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    round_id: int = Query(..., description="Round to update"),
    golfer_id: int = Query(..., description="Golfer to update"),
    playing_handicap: int = Query(..., description="Updated playing handicap"),
):
    return rounds_service.update_playing_handicap(
        session, round_id, golfer_id, playing_handicap
    )
