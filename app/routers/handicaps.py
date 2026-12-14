from datetime import datetime, timedelta, timezone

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

from app.database import handicaps as db_handicap
from app.dependencies import get_current_active_user, get_sql_db_session
from app.models.base import APLGLBaseModel
from app.models.handicap import (
    GolferHandicapIndex,
    HandicapIndexData,
    HandicapUpdateStarted,
    ScoringRecordRound,
    TeePlayingHandicaps,
)
from app.models.qualifying_score import (
    OfficialHandicapIndexInput,
    QualifyingRoundInput,
    QualifyingRoundPreview,
    QualifyingScoreCreate,
    QualifyingScoreRead,
)
from app.models.round import RoundSummary
from app.models.user import User
from app.services import handicaps as handicaps_service
from app.utilities.dates import default_handicap_window, utc_now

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
    return handicaps_service.get_handicap_index_data(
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


@router.post(
    "/qualifying-score/",
    status_code=status.HTTP_201_CREATED,
    response_model=QualifyingScoreRead,
)
def create_qualifying_score(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    qualifying_score: QualifyingScoreCreate,
    use_legacy_handicapping: bool = False,
):
    _require_admin(current_user)
    return handicaps_service.create_qualifying_score(
        session, qualifying_score, use_legacy_handicapping=use_legacy_handicapping
    )


def _require_admin(user: User) -> None:
    """Only admins enter and delete qualifying scores (#437)."""
    if not user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User not authorized to change qualifying scores",
        )


@router.post(
    "/qualifying-score/preview",
    response_model=QualifyingRoundPreview,
)
def preview_qualifying_round(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    qualifying_round: QualifyingRoundInput,
):
    """Scores a qualifying round as posting it would, without saving it."""
    _require_admin(current_user)
    return handicaps_service.preview_qualifying_round(session, qualifying_round)


@router.post(
    "/qualifying-score/round",
    status_code=status.HTTP_201_CREATED,
    response_model=QualifyingScoreRead,
)
def create_qualifying_round(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    qualifying_round: QualifyingRoundInput,
):
    """Saves a qualifying round with the adjusted score and differential
    computed on the server."""
    _require_admin(current_user)
    return handicaps_service.create_qualifying_round(session, qualifying_round)


@router.post(
    "/qualifying-score/official-index",
    status_code=status.HTTP_201_CREATED,
    response_model=list[QualifyingScoreRead],
)
def create_official_index_scores(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    official_index: OfficialHandicapIndexInput,
):
    """Saves an official handicap index as two qualifying scores."""
    _require_admin(current_user)
    return handicaps_service.create_official_index_scores(session, official_index)


@router.get(
    "/qualifying-score/{qualifying_score_id}", response_model=QualifyingScoreRead
)
def read_qualifying_score(
    *, session: Session = Depends(get_sql_db_session), qualifying_score_id: int
):
    return handicaps_service.get_qualifying_score(session, qualifying_score_id)


@router.delete(
    "/qualifying-score/{qualifying_score_id}", status_code=status.HTTP_204_NO_CONTENT
)
def delete_qualifying_score(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    qualifying_score_id: int,
) -> None:
    _require_admin(current_user)
    handicaps_service.delete_qualifying_score(session, qualifying_score_id)


@router.get("/playing-handicaps", response_model=TeePlayingHandicaps)
def get_playing_handicaps(
    *,
    session: Session = Depends(get_sql_db_session),
    tee_id: int = Query(..., description="Tee the golfers play"),
    golfer_ids: list[int] = Query(..., description="Golfers, 1 to 8"),
    date_played: datetime | None = Query(
        default=None, description="Defaults to now (UTC)"
    ),
):
    """Playing handicaps, and handicap and maximum strokes for each hole, for a
    blank scorecard (#433)."""
    return handicaps_service.get_playing_handicaps(
        session, tee_id, golfer_ids, date_played or utc_now()
    )


@router.get("/{golfer_id}", response_model=GolferHandicapIndex)
def get_golfer_handicap_index(
    *, session: Session = Depends(get_sql_db_session), golfer_id: int
):
    return GolferHandicapIndex(
        golfer_id=golfer_id,
        handicap_index=handicaps_service.get_latest_handicap_index(session, golfer_id),
    )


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


@router.post(
    "/update-handicaps",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=HandicapUpdateStarted,
)
def update_handicaps(
    request: UpdateHandicapsRequest,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
):
    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"User '{current_user.name}' not authorized for handicap updates",
        )

    update_end = request.update_end or handicaps_service.default_update_end(
        datetime.now(timezone.utc)
    )
    prior_update_end = request.prior_update_end or update_end - timedelta(days=7)

    background_tasks.add_task(
        handicaps_service.update_golfer_handicaps,
        session=session,
        golfer_id=request.golfer_id,
        prior_end_date=prior_update_end,
        new_end_date=update_end,
        force_update=request.force_update,
        dry_run=request.dry_run,
    )
    return HandicapUpdateStarted(
        golfer_id=request.golfer_id,
        update_end=update_end,
        prior_update_end=prior_update_end,
        force_update=request.force_update,
        dry_run=request.dry_run,
    )
