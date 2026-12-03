from datetime import datetime, timedelta, timezone
from http import HTTPStatus

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Path,
    Query,
    status,
)
from sqlmodel import Session

from app.database import golfers as db_golfers
from app.database import handicaps as db_handicap
from app.dependencies import get_current_active_user, get_sql_db_session
from app.models.base import APLGLBaseModel
from app.models.golfer import GolferUpdate
from app.models.handicap import HandicapIndexData, ScoringRecordRound
from app.models.qualifying_score import (
    QualifyingScoreCreate,
    QualifyingScoreRead,
)
from app.models.responses import OkResponse
from app.models.round import RoundSummary
from app.models.user import User
from app.tasks.handicaps import get_handicap_index_data, update_golfer_handicaps
from app.utilities.apl_handicap_system import APLHandicapSystem
from app.utilities.apl_legacy_handicap_system import APLLegacyHandicapSystem
from app.utilities.dates import default_handicap_window

router = APIRouter(prefix="/handicaps", tags=["Handicaps"])


class QualifyingScoreInfo(QualifyingScoreRead):
    golfer_name: str


@router.get("/scoring-record/id={golfer_id}", response_model=list[RoundSummary])
def get_scoring_record(
    *,
    session: Session = Depends(get_sql_db_session),
    golfer_id: int,
    min_date: datetime | None = Query(
        default=None, description="Defaults to January 1 two years ago (UTC)"
    ),
    max_date: datetime | None = Query(
        default=None, description="Defaults to midnight tomorrow (UTC)"
    ),
    limit: int = Query(default=10),
    use_legacy_handicapping: bool = Query(default=False),
):
    default_min_date, default_max_date = default_handicap_window()
    min_date = min_date or default_min_date
    max_date = max_date or default_max_date
    return db_handicap.get_rounds_in_scoring_record(
        session=session,
        golfer_id=golfer_id,
        min_date=min_date,
        max_date=max_date,
        limit=limit,
        use_legacy_handicapping=use_legacy_handicapping,
    )


@router.get("/handicap-index/id={golfer_id}", response_model=HandicapIndexData)
def get_handicap_index(
    *,
    session: Session = Depends(get_sql_db_session),
    golfer_id: int,
    min_date: datetime | None = Query(
        default=None, description="Defaults to January 1 two years ago (UTC)"
    ),
    max_date: datetime | None = Query(
        default=None, description="Defaults to midnight tomorrow (UTC)"
    ),
    limit: int = Query(default=10),
    include_rounds: bool = Query(default=False),
    use_legacy_handicapping: bool = Query(default=False),
):
    default_min_date, default_max_date = default_handicap_window()
    min_date = min_date or default_min_date
    max_date = max_date or default_max_date
    return get_handicap_index_data(
        session=session,
        golfer_id=golfer_id,
        min_date=min_date,
        max_date=max_date,
        limit=limit,
        include_rounds=include_rounds,
        use_legacy_handicapping=use_legacy_handicapping,
    )


@router.get("/", response_model=list[QualifyingScoreInfo])
def read_qualifying_scores(
    *, session: Session = Depends(get_sql_db_session), year: int
):
    qualifying_score_data = db_handicap.get_qualifying_scores_with_golfers(
        session, year
    )
    return [
        QualifyingScoreInfo(
            id=qualifying_score_db.id,
            golfer_id=qualifying_score_db.golfer_id,
            golfer_name=golfer_db.name,
            year=qualifying_score_db.year,
            type=qualifying_score_db.type,
            score_differential=qualifying_score_db.score_differential,
            date_updated=qualifying_score_db.date_updated,
            date_played=qualifying_score_db.date_played,
            course_name=qualifying_score_db.course_name,
            track_name=qualifying_score_db.track_name,
            tee_name=qualifying_score_db.tee_name,
            tee_gender=qualifying_score_db.tee_gender,
            tee_par=qualifying_score_db.tee_par,
            tee_rating=qualifying_score_db.tee_rating,
            tee_slope=qualifying_score_db.tee_slope,
            gross_score=qualifying_score_db.gross_score,
            adjusted_gross_score=qualifying_score_db.adjusted_gross_score,
        )
        for qualifying_score_db, golfer_db in qualifying_score_data
    ]


@router.post("/qualifying-score/", response_model=QualifyingScoreRead)
def create_qualifying_score(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    qualifying_score: QualifyingScoreCreate,
    use_legacy_handicapping: bool = False,
):
    # TODO: Validate current user credentials
    # Validate and submit qualifying score data
    golfer_db = db_golfers.get_by_id(session, qualifying_score.golfer_id)
    if not golfer_db:
        raise HTTPException(
            HTTPStatus.NOT_FOUND, "Qualifying score data invalid, no such golfer"
        )
    qualifying_score_db = db_handicap.create_qualifying_score(session, qualifying_score)
    # Update golfer handicap index (if possible)
    qualifying_scores_db = db_handicap.get_qualifying_scores_for_golfer(
        session, golfer_db.id
    )
    if len(qualifying_scores_db) > 1:
        if use_legacy_handicapping:
            handicap_system = APLLegacyHandicapSystem()
        else:
            handicap_system = APLHandicapSystem()
        db_golfers.update_golfer(
            session,
            golfer_db.id,
            GolferUpdate(
                handicap_index=handicap_system.compute_handicap_index(
                    record=[
                        qualifying_score.score_differential
                        for qualifying_score in qualifying_scores_db
                    ]
                ),
                handicap_index_updated=datetime.now(timezone.utc),
            ),
        )
    # Commit the qualifying score and any handicap update together
    session.commit()
    session.refresh(qualifying_score_db)
    # Return new qualifying score database entry
    return qualifying_score_db


@router.get(
    "/qualifying-score/{qualifying_score_id}", response_model=QualifyingScoreRead
)
def read_qualifying_score(
    *, session: Session = Depends(get_sql_db_session), qualifying_score_id: int
):
    qualifying_score_db = db_handicap.get_qualifying_score(session, qualifying_score_id)
    if not qualifying_score_db:
        raise HTTPException(
            status_code=HTTPStatus.NOT_FOUND, detail="Qualifying score not found"
        )
    return qualifying_score_db


@router.delete("/qualifying-score/{qualifying_score_id}", response_model=OkResponse)
def delete_qualifying_score(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    qualifying_score_id: int,
):
    # TODO: Validate current user credentials
    qualifying_score_db = db_handicap.delete_qualifying_score(
        session, qualifying_score_id
    )
    if not qualifying_score_db:
        raise HTTPException(
            status_code=HTTPStatus.NOT_FOUND, detail="Qualifying score not found"
        )
    session.commit()
    return {"ok": True}


@router.get("/{golfer_id}", response_model=float | None)
def get_golfer_handicap_index(
    *, session: Session = Depends(get_sql_db_session), golfer_id: int
):
    handicap_history = db_handicap.get_handicap_history_for_golfer(
        session=session, golfer_id=golfer_id
    )
    if len(handicap_history) == 0:
        raise HTTPException(
            HTTPStatus.NOT_FOUND, "No handicap history found for golfer"
        )
    return handicap_history[-1].handicap_index


@router.get("/scoring-record-rounds/{golfer_id}")
def get_golfer_scoring_record_rounds(
    *,
    session: Session = Depends(get_sql_db_session),
    golfer_id: int = Path(..., description="Golfer identifier"),
    year: int | None = Query(None, description="Year for filtering scoring record"),
) -> list[ScoringRecordRound]:
    return db_handicap.get_scoring_record_rounds_for_golfer(
        session=session, golfer_id=golfer_id, year=year
    )


class UpdateHandicapsRequest(APLGLBaseModel):
    golfer_id: int | None = None
    update_end: datetime | None = None
    prior_update_end: datetime | None = None
    force_update: bool = False
    dry_run: bool = False


@router.post("/update-handicaps")
def update_handicaps(
    request: UpdateHandicapsRequest,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
) -> str:
    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"User '{current_user.name}' not authorized for handicap updates",
        )

    if request.update_end is not None:
        update_end = request.update_end
    else:
        sunday_current = datetime.now(timezone.utc) - timedelta(
            days=(datetime.now(timezone.utc).weekday() + 1) % 7
        )
        update_end = sunday_current + timedelta(days=1)

    if request.prior_update_end is not None:
        prior_update_end = request.prior_update_end
    else:
        prior_update_end = update_end - timedelta(days=7)

    background_tasks.add_task(
        update_golfer_handicaps,
        session=session,
        golfer_id=request.golfer_id,
        prior_end_date=prior_update_end,
        new_end_date=update_end,
        force_update=request.force_update,
        dry_run=request.dry_run,
    )
    return f"Initiated {'(dry-run)' if request.dry_run else ''} handicap update ending {update_end} (prior end {prior_update_end}"
