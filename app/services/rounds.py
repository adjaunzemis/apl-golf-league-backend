"""Round rules: scoring holes, submitting rounds, and correcting them."""

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlmodel import Session

from app.database import courses as db_courses
from app.database import golfers as db_golfers
from app.database import rounds as db_rounds
from app.exceptions import ConflictError, NotFoundError, ValidationError
from app.models.hole import Hole
from app.models.hole_result import (
    HoleResult,
    HoleResultCreate,
    HoleResultSubmissionResponse,
    HoleResultUpdate,
)
from app.models.round import (
    Round,
    RoundCreate,
    RoundResults,
    RoundSubmissionRequest,
    RoundSubmissionResponse,
    RoundType,
    RoundUpdate,
)
from app.services import scoring as scoring_service
from app.utilities.apl_handicap_system import APLHandicapSystem
from app.utilities.apl_legacy_handicap_system import APLLegacyHandicapSystem
from app.utilities.handicap_systems import get_handicap_system_for_year


@dataclass(frozen=True)
class HoleScore:
    handicap_strokes: int
    adjusted_gross_score: int
    net_score: int


def score_hole(
    handicap_system: APLHandicapSystem | APLLegacyHandicapSystem,
    *,
    par: int,
    stroke_index: int,
    gross_score: int,
    playing_handicap: int,
) -> HoleScore:
    """Handicap strokes, adjusted gross score and net score for one hole."""
    handicap_strokes = handicap_system.compute_hole_handicap_strokes(
        stroke_index, playing_handicap
    )
    return HoleScore(
        handicap_strokes=handicap_strokes,
        adjusted_gross_score=handicap_system.compute_hole_adjusted_gross_score(
            par=par,
            stroke_index=stroke_index,
            score=gross_score,
            course_handicap=playing_handicap,
        ),
        net_score=gross_score - handicap_strokes,
    )


# --- Reads -----------------------------------------------------------------------


def get_rounds(
    session: Session, golfer_id: int | None = None, year: int | None = None
) -> list[RoundResults]:
    """Flight rounds, then tournament rounds, for the golfer and/or year."""
    round_query_data = db_rounds.get_round_ids_and_types(
        session, golfer_id=golfer_id, year=year
    )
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


def get_round(session: Session, round_id: int) -> Round:
    """Raises NotFoundError if the round doesn't exist."""
    round_db = db_rounds.get_round(session, round_id)
    if round_db is None:
        raise NotFoundError("Round not found")
    return round_db


def get_hole_result(session: Session, hole_result_id: int) -> HoleResult:
    """Raises NotFoundError if the hole result doesn't exist."""
    hole_result_db = db_rounds.get_hole_result(session, hole_result_id)
    if hole_result_db is None:
        raise NotFoundError("Hole result not found")
    return hole_result_db


# --- Rounds and hole results -------------------------------------------------------


def create_round(session: Session, round: RoundCreate) -> Round:
    round_db = db_rounds.create_round(session, Round.model_validate(round))
    session.commit()
    session.refresh(round_db)
    return round_db


def update_round(session: Session, round_id: int, round: RoundUpdate) -> Round:
    """Raises NotFoundError if the round doesn't exist."""
    round_db = db_rounds.update_round(session, round_id, round)
    if round_db is None:
        raise NotFoundError("Round not found")
    session.commit()
    session.refresh(round_db)
    return round_db


def delete_round(session: Session, round_id: int) -> None:
    """Raises NotFoundError if the round doesn't exist."""
    if db_rounds.delete_round(session, round_id) is None:
        raise NotFoundError("Round not found")
    session.commit()


def create_hole_result(session: Session, hole_result: HoleResultCreate) -> HoleResult:
    hole_result_db = db_rounds.create_hole_result(session, hole_result)
    session.commit()
    session.refresh(hole_result_db)
    return hole_result_db


def update_hole_result(
    session: Session, hole_result_id: int, hole_result: HoleResultUpdate
) -> HoleResult:
    """Raises NotFoundError if the hole result doesn't exist."""
    hole_result_db = db_rounds.update_hole_result(session, hole_result_id, hole_result)
    if hole_result_db is None:
        raise NotFoundError("Hole result not found")
    session.commit()
    session.refresh(hole_result_db)
    return hole_result_db


def delete_hole_result(session: Session, hole_result_id: int) -> None:
    """Raises NotFoundError if the hole result doesn't exist."""
    if db_rounds.delete_hole_result(session, hole_result_id) is None:
        raise NotFoundError("Hole result not found")
    session.commit()


# --- Submitting and correcting rounds ----------------------------------------------


def submit_round(
    session: Session, round: RoundSubmissionRequest
) -> RoundSubmissionResponse:
    """Validates the scores and saves the round, golfer and hole results together.

    Raises ValidationError for invalid scoring and NotFoundError for a missing
    golfer or hole.
    """
    round_validated = scoring_service.validate_round(round)
    if not round_validated.is_valid:
        raise ValidationError("Cannot submit round with invalid scoring")

    golfer_db = db_golfers.get_by_id(session, round.golfer_id)
    if golfer_db is None:
        raise NotFoundError(f"Golfer (id={round.golfer_id}) not found")

    holes_db = db_courses.get_holes_by_tee_id(session, round.tee_id)
    if len(holes_db) != len(round.holes):
        raise NotFoundError(
            f"Expected {len(round.holes)} holes, found {len(holes_db)} "
            f"in database for tee (id={round.tee_id})"
        )
    holes_by_number: dict[int, Hole] = {}
    for hole in sorted(holes_db, key=lambda h: h.number):
        holes_by_number.setdefault(hole.number, hole)  # first one wins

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

    round_golfer_link_db = db_rounds.add_round_golfer(
        session,
        round_id=round_db.id,
        golfer_id=golfer_db.id,
        playing_handicap=round.course_handicap,
    )

    hole_results_db: list[HoleResult] = []
    for hole_validated in round_validated.holes:
        hole_db = holes_by_number.get(hole_validated.number)
        if hole_db is None:
            raise NotFoundError(
                f"Hole #{hole_validated.number} for tee (id={round.tee_id}) not found"
            )
        hole_results_db.append(
            db_rounds.add_hole_result(
                session,
                HoleResult(
                    round_id=round_db.id,
                    hole_id=hole_db.id,
                    handicap_strokes=hole_validated.handicap_strokes,
                    gross_score=hole_validated.gross_score,
                    adjusted_gross_score=hole_validated.adjusted_gross_score,
                    net_score=hole_validated.net_score,
                ),
            )
        )

    # Commit the round, golfer link and hole results together
    session.commit()

    validated_by_number = {}
    for hole_validated in round_validated.holes:
        validated_by_number.setdefault(hole_validated.number, hole_validated)
    holes_response: list[HoleResultSubmissionResponse] = []
    for hole_result_db in hole_results_db:
        hole_validated = validated_by_number.get(hole_result_db.hole.number)
        if hole_validated is None:
            raise NotFoundError(
                f"Validated results for hole #{hole_result_db.hole.number} not found"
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
        golfer_id=golfer_db.id,
        tee_id=round_db.tee_id,
        round_type=round_db.type,
        scoring_type=round_db.scoring_type,
        date_played=round_db.date_played,
        course_handicap=round_golfer_link_db.playing_handicap,
        holes=holes_response,
        is_valid=round_validated.is_valid,
    )


def _get_single_golfer_link(session: Session, round_id: int, golfer_id: int):
    """The round, and its only golfer link, after checking both records exist."""
    round_db = get_round(session, round_id)
    if db_golfers.get_by_id(session, golfer_id) is None:
        raise NotFoundError("Golfer not found")

    links = db_rounds.get_round_golfer_links(session, round_id)
    if len(links) != 1:
        raise ConflictError(f"Expected 1 round-golfer link, found {len(links)}")
    return round_db, links[0]


def replace_round_golfer(session: Session, round_id: int, golfer_id: int) -> Round:
    """Moves a single-golfer round to another golfer, keeping the playing handicap."""
    round_db, link = _get_single_golfer_link(session, round_id, golfer_id)
    if link.golfer_id == golfer_id:
        raise ConflictError("Golfer already assigned to this round")

    db_rounds.replace_round_golfer(session, link, golfer_id)
    session.commit()
    session.refresh(round_db)
    return round_db


def update_playing_handicap(
    session: Session, round_id: int, golfer_id: int, playing_handicap: int
) -> Round:
    """Sets the golfer's playing handicap and rescores the round's holes with
    the handicap system of the year it was played."""
    round_db, link = _get_single_golfer_link(session, round_id, golfer_id)
    if link.golfer_id != golfer_id:
        raise ValidationError("Golfer is not assigned to this round")
    if link.playing_handicap == playing_handicap:
        raise ConflictError(f"Playing handicap is already {link.playing_handicap}")

    handicap_system = get_handicap_system_for_year(round_db.date_played.year)
    for hole_result_data in db_rounds.get_hole_results_for_rounds(
        session=session, round_ids=[round_db.id]
    ):
        score = score_hole(
            handicap_system,
            par=hole_result_data.par,
            stroke_index=hole_result_data.stroke_index,
            gross_score=hole_result_data.gross_score,
            playing_handicap=playing_handicap,
        )
        db_rounds.update_hole_result(
            session,
            hole_result_data.hole_result_id,
            HoleResultUpdate(
                handicap_strokes=score.handicap_strokes,
                adjusted_gross_score=score.adjusted_gross_score,
                net_score=score.net_score,
            ),
        )

    db_rounds.set_round_golfer_playing_handicap(session, link, playing_handicap)
    session.commit()
    session.refresh(round_db)
    return round_db
