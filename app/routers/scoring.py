from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlmodel import Session

from app.dependencies import get_current_active_user, get_sql_db_session
from app.models.scoring_audit import ScoringAuditReport
from app.models.user import User
from app.services import scoring_audit as scoring_audit_service

router = APIRouter(prefix="/scoring", tags=["Scoring"])


@router.get("/audit", response_model=ScoringAuditReport)
def audit_stored_scores(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    year: int = Query(..., ge=2000, description="Year of the rounds and flights"),
):
    """Stored hole results and match points for the year that differ from the
    current scoring rules. Changes nothing."""
    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"User '{current_user.name}' not authorized to audit scores",
        )
    return scoring_audit_service.audit_stored_scores(session, year)
