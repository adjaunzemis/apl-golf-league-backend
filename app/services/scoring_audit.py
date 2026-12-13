"""Audit of stored scores against the scoring rules (#432).

Recomputes stored hole results and match points with the current rules and
reports where they differ. Read-only: stored results change only by an
explicit decision after the report is reviewed (#431, D9).
"""

from datetime import datetime, timezone

from sqlmodel import Session

from app.database import matches as db_matches
from app.database import rounds as db_rounds
from app.models.hole_result import HoleResultValidationRequest
from app.models.match import MatchData
from app.models.round import (
    RoundResults,
    RoundValidationRequest,
    RoundValidationResponse,
)
from app.models.scoring_audit import (
    HoleResultMismatch,
    MatchPointsMismatch,
    ScoringAuditReport,
)
from app.services import rounds as rounds_service
from app.services import scoring as scoring_service
from app.utilities.handicap_systems import get_handicap_system_for_year


def audit_stored_scores(session: Session, year: int) -> ScoringAuditReport:
    """Checks the year's stored hole results and match points."""
    report = ScoringAuditReport(year=year)
    _audit_hole_results(session, year, report)
    _audit_match_points(session, year, report)
    return report


def _audit_hole_results(session: Session, year: int, report: ScoringAuditReport):
    rows = db_rounds.get_rounds_with_golfer_links_since(
        session,
        datetime(year, 1, 1, tzinfo=timezone.utc),
        max_date=datetime(year + 1, 1, 1, tzinfo=timezone.utc),
    )
    # A group round links each golfer with the same playing handicap: check it once
    rounds = {}
    for round_db, link_db, golfer_db in sorted(rows, key=lambda row: row[0].id):
        rounds.setdefault(round_db.id, (round_db, link_db, golfer_db))

    holes_by_round = db_rounds.get_hole_results_by_round(session, list(rounds))
    for round_id, (round_db, link_db, golfer_db) in rounds.items():
        if link_db.playing_handicap is None:
            report.rounds_skipped += 1
            continue
        report.rounds_checked += 1
        handicap_system = get_handicap_system_for_year(round_db.date_played.year)
        for hole in holes_by_round.get(round_id, []):
            report.hole_results_checked += 1
            expected = rounds_service.score_hole(
                handicap_system,
                par=hole.par,
                stroke_index=hole.stroke_index,
                gross_score=hole.gross_score,
                playing_handicap=link_db.playing_handicap,
            )
            stored = (
                hole.handicap_strokes,
                hole.adjusted_gross_score,
                hole.net_score,
            )
            if stored == (
                expected.handicap_strokes,
                expected.adjusted_gross_score,
                expected.net_score,
            ):
                continue
            report.hole_result_mismatches.append(
                HoleResultMismatch(
                    round_id=round_id,
                    date_played=round_db.date_played,
                    golfer_id=golfer_db.id,
                    golfer_name=golfer_db.name,
                    playing_handicap=link_db.playing_handicap,
                    hole_number=hole.number,
                    par=hole.par,
                    stroke_index=hole.stroke_index,
                    gross_score=hole.gross_score,
                    stored_handicap_strokes=hole.handicap_strokes,
                    expected_handicap_strokes=expected.handicap_strokes,
                    stored_adjusted_gross_score=hole.adjusted_gross_score,
                    expected_adjusted_gross_score=expected.adjusted_gross_score,
                    stored_net_score=hole.net_score,
                    expected_net_score=expected.net_score,
                )
            )


def _audit_match_points(session: Session, year: int, report: ScoringAuditReport):
    match_ids = db_matches.get_match_ids_for_year(session, year)
    for match in db_matches.get_matches_by_ids(session, match_ids):
        expected = _expected_match_points(match)
        if expected is None:
            report.matches_skipped += 1
            continue
        report.matches_checked += 1
        expected_home_score, expected_away_score = expected
        if (match.home_score, match.away_score) == expected:
            continue
        report.match_points_mismatches.append(
            MatchPointsMismatch(
                match_id=match.match_id,
                flight_name=match.flight_name,
                week=match.week,
                home_team_name=match.home_team_name,
                away_team_name=match.away_team_name,
                stored_home_score=match.home_score,
                expected_home_score=expected_home_score,
                stored_away_score=match.away_score,
                expected_away_score=expected_away_score,
            )
        )


def _expected_match_points(match: MatchData) -> tuple[float, float] | None:
    """Points from the match's stored rounds, or None if they can't be scored."""
    rounds = match.rounds or []
    home_rounds = [r for r in rounds if r.team_id == match.home_team_id]
    away_rounds = [r for r in rounds if r.team_id == match.away_team_id]
    if not home_rounds or not away_rounds:
        return None
    if any(r.golfer_playing_handicap is None for r in home_rounds + away_rounds):
        return None
    if len({len(r.holes) for r in home_rounds + away_rounds}) != 1:
        return None
    if len(home_rounds[0].holes) == 0:
        return None

    _, home_score, away_score = scoring_service.compute_match_results(
        home_team_rounds=[_scored_round(r) for r in home_rounds],
        away_team_rounds=[_scored_round(r) for r in away_rounds],
        date_played=home_rounds[0].date_played,
    )
    return home_score, away_score


def _scored_round(round_results: RoundResults) -> RoundValidationResponse:
    return scoring_service.validate_round(
        RoundValidationRequest(
            date_played=round_results.date_played,
            course_handicap=round_results.golfer_playing_handicap,
            holes=[
                HoleResultValidationRequest(
                    number=hole.number,
                    par=hole.par,
                    stroke_index=hole.stroke_index,
                    gross_score=hole.gross_score,
                )
                for hole in sorted(round_results.holes, key=lambda h: h.number)
            ],
        )
    )
