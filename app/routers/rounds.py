from datetime import datetime, timezone
from typing import List

from fastapi import APIRouter, Depends, Query, status
from fastapi.exceptions import HTTPException
from sqlmodel import Session

from app.database import courses as db_courses
from app.database import golfers as db_golfers
from app.database import rounds as db_rounds
from app.dependencies import get_current_active_user, get_sql_db_session
from app.models.hole_result import (
    HoleResult,
    HoleResultCreate,
    HoleResultRead,
    HoleResultReadWithHole,
    HoleResultSubmissionResponse,
    HoleResultUpdate,
)
from app.models.round import (
    Round,
    RoundCreate,
    RoundRead,
    RoundReadWithData,
    RoundResults,
    RoundSubmissionRequest,
    RoundSubmissionResponse,
    RoundType,
    RoundUpdate,
    RoundValidationRequest,
    RoundValidationResponse,
)
from app.models.user import User
from app.utilities import scoring
from app.utilities.apl_handicap_system import APLHandicapSystem
from app.utilities.apl_legacy_handicap_system import APLLegacyHandicapSystem

router = APIRouter(prefix="/rounds", tags=["Rounds"])


@router.get("/", response_model=List[RoundResults])
async def read_rounds(
    *,
    session: Session = Depends(get_sql_db_session),
    golfer_id: int | None = Query(default=None, ge=0),
    year: int | None = Query(default=None, ge=2000),
):
    round_query_data = db_rounds.get_round_ids_and_types(
        session, golfer_id=golfer_id, year=year
    )
    # Return round data list
    round_data = db_rounds.get_flight_rounds(
        session=session,
        round_ids=(
            round_id
            for round_id, round_type in round_query_data
            if round_type == RoundType.FLIGHT
        ),
    )
    for round_id, round_type in round_query_data:
        if round_type == RoundType.TOURNAMENT:
            tournament_id = db_rounds.get_tournament_id_for_round(session, round_id)
            round_data += db_rounds.get_tournament_rounds(
                session=session,
                tournament_id=tournament_id,
                round_ids=(round_id,),
                golfer_id=golfer_id,
            )
    return round_data


@router.post("/", response_model=RoundRead)
async def create_round(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    round: RoundCreate,
):
    round_db = db_rounds.create_round(session, Round.model_validate(round))
    session.commit()
    session.refresh(round_db)
    return round_db


@router.get("/{round_id}", response_model=RoundReadWithData)
async def read_round(*, session: Session = Depends(get_sql_db_session), round_id: int):
    round_db = db_rounds.get_round(session, round_id)
    if not round_db:
        raise HTTPException(status_code=404, detail="Round not found")
    return round_db


@router.patch("/{round_id}", response_model=RoundRead)
async def update_round(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    round_id: int,
    round: RoundUpdate,
):
    round_db = db_rounds.update_round(session, round_id, round)
    if not round_db:
        raise HTTPException(status_code=404, detail="Round not found")
    session.commit()
    session.refresh(round_db)
    return round_db


@router.delete("/{round_id}")
async def delete_round(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    round_id: int,
):
    round_db = db_rounds.delete_round(session, round_id)
    if not round_db:
        raise HTTPException(status_code=404, detail="Round not found")
    session.commit()
    # TODO: Delete related resources (match-round-links, round-golfer-links, hole results, etc.)
    return {"ok": True}


@router.get("/hole_results/", response_model=List[HoleResultRead])
async def read_hole_results(
    *,
    session: Session = Depends(get_sql_db_session),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, le=100),
):
    return db_rounds.get_hole_results(session, offset=offset, limit=limit)


@router.post("/hole_results/", response_model=HoleResultRead)
async def create_hole_result(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    hole_result: HoleResultCreate,
):
    hole_result_db = db_rounds.create_hole_result(session, hole_result)
    session.commit()
    session.refresh(hole_result_db)
    return hole_result_db


@router.get("/hole_results/{hole_result_id}", response_model=HoleResultReadWithHole)
async def read_hole_result(
    *, session: Session = Depends(get_sql_db_session), hole_result_id: int
):
    hole_result_db = db_rounds.get_hole_result(session, hole_result_id)
    if not hole_result_db:
        raise HTTPException(status_code=404, detail="Hole result not found")
    return hole_result_db


@router.patch("/hole_results/{hole_result_id}", response_model=HoleResultRead)
async def update_hole_result(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    hole_result_id: int,
    hole_result: HoleResultUpdate,
):
    hole_result_db = db_rounds.update_hole_result(session, hole_result_id, hole_result)
    if not hole_result_db:
        raise HTTPException(status_code=404, detail="Hole result not found")
    session.commit()
    session.refresh(hole_result_db)
    return hole_result_db


@router.delete("/hole_results/{hole_result_id}")
async def delete_hole_result(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    hole_result_id: int,
):
    hole_result_db = db_rounds.delete_hole_result(session, hole_result_id)
    if not hole_result_db:
        raise HTTPException(status_code=404, detail="Hole result not found")
    session.commit()
    return {"ok": True}


@router.post("/validate/", response_model=RoundValidationResponse)
async def validate_round(*, round: RoundValidationRequest):
    return scoring.validate_round(round)


@router.post("/submit/", response_model=RoundSubmissionResponse)
async def submit_round(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    round: RoundSubmissionRequest,
):
    # Validate round scoring data
    round_validated = scoring.validate_round(round)
    if not round_validated.is_valid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot submit round with invalid scoring",
        )

    # Get golfer from database
    golfer_db = db_golfers.get_by_id(session, round.golfer_id)
    if golfer_db is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Golfer (id={round.golfer_id}) not found",
        )

    # Get holes from database
    holes_db = db_courses.get_holes_by_tee_id(session, round.tee_id)
    if len(holes_db) != len(round.holes):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Expected {len(round.holes)} holes, found {len(holes_db)} in database for tee (id={round.tee_id})",
        )
    holes_db = sorted(holes_db, key=lambda h: h.number)

    # Add round to database
    round_db = db_rounds.create_round(
        session,
        Round(
            tee_id=round.tee_id,
            type=round.round_type,
            scoring_type=round.scoring_type,
            date_played=datetime(
                year=round.date_played.year,
                month=round.date_played.month,
                day=round.date_played.day,
                tzinfo=timezone.utc,
            ),
            date_updated=datetime.now(timezone.utc),
        ),
    )

    # Link round to golfer
    round_golfer_link_db = db_rounds.add_round_golfer(
        session,
        round_id=round_db.id,
        golfer_id=golfer_db.id,
        playing_handicap=round.course_handicap,
    )

    # Add hole results to database
    hole_results_db: list[HoleResult] = []
    for hole_validated in round_validated.holes:
        hole_db = next(
            filter(lambda h: h.number == hole_validated.number, holes_db), None
        )
        if hole_db is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Hole #{hole_validated.number} for tee (id={round.tee_id}) not found",
            )

        hole_result_db = HoleResult(
            round_id=round_db.id,
            hole_id=hole_db.id,
            handicap_strokes=hole_validated.handicap_strokes,
            gross_score=hole_validated.gross_score,
            adjusted_gross_score=hole_validated.adjusted_gross_score,
            net_score=hole_validated.net_score,
        )
        hole_results_db.append(db_rounds.add_hole_result(session, hole_result_db))

    # Commit the round, golfer link and hole results together
    session.commit()

    # Construct response from database objects
    holes_response: list[HoleResultSubmissionResponse] = []
    for hole_result_db in hole_results_db:
        hole_validated = next(
            filter(
                lambda h: h.number == hole_result_db.hole.number, round_validated.holes
            ),
            None,
        )
        if hole_validated is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Validated results for hole #{hole_result_db.hole.number} not found",
            )

        holes_response.append(
            HoleResultSubmissionResponse(
                hole_result_id=hole_result_db.id,
                hole_id=hole_result_db.hole_id,
                number=hole_result_db.hole.number,
                par=hole_result_db.hole.par,
                stroke_index=hole_result_db.hole.stroke_index,
                gross_score=hole_result_db.gross_score,
                handicap_strokes=hole_result_db.handicap_strokes,
                adjusted_gross_score=hole_result_db.adjusted_gross_score,
                net_score=hole_result_db.net_score,
                max_gross_score=hole_validated.max_gross_score,
                is_valid=hole_validated.is_valid,
            )
        )

    return RoundSubmissionResponse(
        round_id=round_db.id,
        golfer_id=round_db.id,
        tee_id=round_db.tee_id,
        round_type=round_db.type,
        scoring_type=round_db.scoring_type,
        date_played=round_db.date_played,
        course_handicap=round_golfer_link_db.playing_handicap,
        holes=holes_response,
        is_valid=round_validated.is_valid,
    )


@router.patch("/golfer/", response_model=RoundReadWithData)
async def update_round_golfer_link(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    round_id: int = Query(..., description="Round to update"),
    golfer_id: int = Query(..., description="Updated golfer to link to round"),
):
    # Validate request query parameters
    round_db = db_rounds.get_round(session, round_id)
    if round_db is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Round not found"
        )

    golfer_db = db_golfers.get_by_id(session, golfer_id)
    if golfer_db is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Golfer not found"
        )

    round_golfer_links_db = db_rounds.get_round_golfer_links(session, round_id)
    if len(round_golfer_links_db) != 1:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Expected 1 round-golfer link, found {len(round_golfer_links_db)}",
        )

    round_golfer_link_db = round_golfer_links_db[0]
    if round_golfer_link_db.golfer_id == golfer_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Golfer already assigned to this round",
        )

    # Link round to new golfer, keeping the playing handicap
    db_rounds.replace_round_golfer(session, round_golfer_link_db, golfer_db.id)

    session.commit()
    session.refresh(round_db)
    return round_db


@router.patch("/playing-handicap/", response_model=RoundReadWithData)
async def update_round_golfer_playing_handicap(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    round_id: int = Query(..., description="Round to update"),
    golfer_id: int = Query(..., description="Golfer to update"),
    playing_handicap: int = Query(..., description="Updated playing handicap"),
):
    # Validate request query parameters
    round_db = db_rounds.get_round(session, round_id)
    if round_db is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Round not found"
        )

    golfer_db = db_golfers.get_by_id(session, golfer_id)
    if golfer_db is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Golfer not found"
        )

    round_golfer_links_db = db_rounds.get_round_golfer_links(session, round_id)
    if len(round_golfer_links_db) != 1:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Expected 1 round-golfer link, found {len(round_golfer_links_db)}",
        )

    round_golfer_link_db = round_golfer_links_db[0]
    if round_golfer_link_db.golfer_id != golfer_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Golfer is not assigned to this round",
        )
    if round_golfer_link_db.playing_handicap == playing_handicap:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Playing handicap is already {round_golfer_link_db.playing_handicap}",
        )

    # Determine handicapping system by year
    # TODO: Make a utility/factory for this
    if round_db.date_played.year >= 2022:
        ahs = APLHandicapSystem()
    else:
        ahs = APLLegacyHandicapSystem()

    # Update hole results
    hole_results_data = db_rounds.get_hole_results_for_rounds(
        session=session, round_ids=[round_db.id]
    )
    for hole_result_data in hole_results_data:
        handicap_strokes = ahs.compute_hole_handicap_strokes(
            hole_result_data.stroke_index, playing_handicap
        )
        db_rounds.update_hole_result(
            session,
            hole_result_data.hole_result_id,
            HoleResultUpdate(
                handicap_strokes=handicap_strokes,
                adjusted_gross_score=ahs.compute_hole_adjusted_gross_score(
                    hole_result_data.par,
                    hole_result_data.stroke_index,
                    hole_result_data.gross_score,
                    playing_handicap,
                ),
                net_score=hole_result_data.gross_score - handicap_strokes,
            ),
        )

    # Update playing handicap in round golfer link
    db_rounds.set_round_golfer_playing_handicap(
        session, round_golfer_link_db, playing_handicap
    )

    session.commit()
    session.refresh(round_db)
    return round_db
