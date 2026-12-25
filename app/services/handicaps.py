"""Handicap rules: handicap indexes, weekly updates, and qualifying scores."""

import asyncio
from datetime import datetime, timedelta, timezone

from fastapi_mail import FastMail, MessageSchema, MessageType
from loguru import logger
from sqlmodel import Session

from app.database import courses as db_courses
from app.database import golfers as db_golfers
from app.database import handicaps as db_handicaps
from app.database import officers as db_officers
from app.database import rounds as db_rounds
from app.exceptions import NotFoundError, ValidationError
from app.models.golfer import Golfer, GolferUpdate
from app.models.handicap import (
    GolferPlayingHandicap,
    HandicapIndexData,
    HolePlayingInfo,
    ScorecardPreview,
    ScorecardPreviewGolfer,
    ScorecardPreviewInput,
    ScorecardSideHole,
    TeePlayingHandicaps,
)
from app.models.hole import Hole
from app.models.hole_result import HoleResultUpdate
from app.models.qualifying_score import (
    OfficialHandicapIndexInput,
    QualifyingHolePreview,
    QualifyingRoundInput,
    QualifyingRoundPreview,
    QualifyingScore,
    QualifyingScoreCreate,
    QualifyingScoreType,
)
from app.models.round import RoundUpdate
from app.models.tee import Tee
from app.services import rounds as rounds_service
from app.utilities.apl_handicap_system import APLHandicapSystem
from app.utilities.apl_legacy_handicap_system import APLLegacyHandicapSystem
from app.utilities.dates import league_midnight
from app.utilities.email import get_email_config
from app.utilities.handicap_systems import get_handicap_system_for_year


def get_handicap_index_data(
    session: Session,
    golfer_id: int,
    min_date: datetime,
    max_date: datetime,
    limit: int = 20,
    include_rounds: bool = False,
    use_legacy_handicapping: bool = False,
) -> HandicapIndexData:
    """
    Extracts round data for golfer's scoring record and computes handicap index.

    Parameters
    ----------
    session : Session
        database session
    golfer_id : int
        golfer identifier in database
    min_date : date
        earliest date allowed for rounds in the scoring record
    max_date : date
        latest date allowed for rounds in the scoring record
        Note: rounds after this date will be in the "pending" scoring record
    limit : int, optional
        maximum rounds allowed in scoring record
        Default: 20
    include_record : boolean, optional
        if true, includes rounds in scoring records with result
        Default: False
    use_legacy_handicapping : boolean, optional
        if true, uses APL legacy handicapping system
        Default: False

    Returns
    -------
    data : HandicapIndexData
        computed handicap index and supporting data if requested

    """
    if use_legacy_handicapping:
        handicap_system = APLLegacyHandicapSystem()
    else:
        handicap_system = APLHandicapSystem()
    # Process active scoring record (between min_date and max_date)
    active_index = None
    active_rounds = db_handicaps.get_rounds_in_scoring_record(
        session=session,
        golfer_id=golfer_id,
        min_date=min_date,
        max_date=max_date,
        limit=limit,
        use_legacy_handicapping=use_legacy_handicapping,
    )
    active_record = [r.score_differential for r in active_rounds]
    if len(active_record) > 0:
        active_index = handicap_system.compute_handicap_index(record=active_record)
    # Process pending scoring record (between max_date and now)
    pending_rounds = []
    pending_index = None
    pending_date_start = max_date + timedelta(days=1)
    if datetime.now(timezone.utc).date() > pending_date_start.date():
        pending_rounds = db_handicaps.get_rounds_in_scoring_record(
            session=session,
            golfer_id=golfer_id,
            min_date=pending_date_start,
            max_date=datetime.now(timezone.utc) + timedelta(days=1),
            limit=limit,
            use_legacy_handicapping=use_legacy_handicapping,
        )
        pending_record = [r.score_differential for r in pending_rounds]
        if len(pending_record) > 0:
            # Top up with the most recent active rounds, up to `limit` rounds
            pending_record = (pending_record + active_record)[:limit]
            pending_index = handicap_system.compute_handicap_index(
                record=pending_record
            )
    # Return results
    data = HandicapIndexData(
        active_date=datetime.combine(max_date, datetime.min.time())
        .astimezone()
        .replace(microsecond=0)
        .isoformat(),
        active_handicap_index=active_index,
        pending_handicap_index=pending_index,
    )
    if include_rounds:
        data.active_rounds = active_rounds
        data.pending_rounds = pending_rounds
    return data


def update_golfer_handicaps(
    *,
    session: Session,
    prior_end_date: datetime,
    new_end_date: datetime,
    min_date: datetime | None = None,
    golfer_id: int | None = None,
    force_update: bool = False,
    dry_run: bool = False,
):
    """
    Updates handicap index for each golfer with pending rounds.

    Parameters
    ----------
    session : Session
        database session
    prior_end_date : datetime
        end date of prior handicap update
    new_end_date : datetime
        end date for current handicap update
    min_date: datetime | None
        earliest allowed date for rounds in scoring record
        Default: None, uses default (end date minus three calendar years)
    golfer_id: int | None
        specific golfer to update handicap index
        Default: None, all golfers
    force_update: bool, optional
        if true, updates handicap index regardless of mismatches or pending rounds
        Default: False
    dry_run : bool, optional
        if true, does not commit changes to database records
        Default: False

    """
    logger.info(
        f"Starting handicap update: prior={prior_end_date}, new={new_end_date}, force_update={force_update}"
    )
    if dry_run:
        logger.info("NOTE: Dry-run, won't commit changes to database!")

    if min_date is None:
        min_date = datetime(new_end_date.year - 3, 1, 1, tzinfo=timezone.utc)
    logger.info(f"Minimum date for rounds in handicap consideration: {min_date}")

    if golfer_id is not None:
        golfer_db = db_golfers.get_by_id(session, golfer_id)
        if golfer_db is None:
            raise NotFoundError(
                f"Unable to find golfer with id= {golfer_id} for handicap update"
            )
        golfers_db = [golfer_db]
    else:
        golfers_db = sorted(db_golfers.get_all(session), key=lambda g: g.id)

    updates_info: list[dict] = []
    for golfer_db in golfers_db:
        prior_handicap_index_data = get_handicap_index_data(
            session=session,
            golfer_id=golfer_db.id,
            min_date=min_date,
            max_date=prior_end_date,
            limit=10,
            include_rounds=True,
            use_legacy_handicapping=False,
        )
        new_handicap_index_data = get_handicap_index_data(
            session=session,
            golfer_id=golfer_db.id,
            min_date=min_date,
            max_date=new_end_date,
            limit=10,
            include_rounds=True,
            use_legacy_handicapping=False,
        )

        current_handicap_index = golfer_db.handicap_index
        new_handicap_index = new_handicap_index_data.active_handicap_index

        if current_handicap_index is None and new_handicap_index is None:
            continue

        update_required = False
        update_reasons = []
        if force_update:
            update_required = True
            update_reasons.append("forced")

        if new_handicap_index != current_handicap_index:
            update_required = True
            update_reasons.append("golfer handicap index mismatch")

        for pending_round in prior_handicap_index_data.pending_rounds:
            if pending_round in new_handicap_index_data.active_rounds:
                update_required = True
                update_reasons.append("pending rounds")
                break

        if update_required:
            logger.info(
                f"Updating handicap index for '{golfer_db.name}' (id={golfer_db.id}): db={current_handicap_index}, prior={prior_handicap_index_data.active_handicap_index}, new={new_handicap_index} : "
                + ", ".join(update_reasons)
            )
            updates_info.append(
                {
                    "golfer_name": golfer_db.name,
                    "golfer_id": golfer_db.id,
                    "index_prior": current_handicap_index,
                    "index_new": new_handicap_index,
                    "reasons": ", ".join(update_reasons),
                }
            )
            if not dry_run:
                db_golfers.update_golfer(
                    session,
                    golfer_db.id,
                    GolferUpdate(
                        handicap_index=new_handicap_index,
                        handicap_index_updated=datetime.now(timezone.utc),
                    ),
                )

    if not dry_run:
        logger.info("Committing handicap updates to database...")
        session.commit()  # update all handicaps at once

    logger.info("Completed handicap update!")

    # TODO: Get active year handicappers
    handicappers = db_officers.get_officers_with_role(
        session, year=new_end_date.year, role="Handicapper"
    )

    if len(handicappers) > 0:
        logger.info(
            f"Sending handicap update report to {len(handicappers)} handicapper(s)..."
        )
        message = MessageSchema(
            subject=f"[APL Golf League] Handicap Update Report {'(Dry-Run)' if dry_run else ''} - {datetime.now(timezone.utc).date().isoformat()}",
            recipients=[hc.email for hc in handicappers if hc.email is not None],
            template_body={
                "update_date": datetime.now(timezone.utc)
                .replace(microsecond=0)
                .isoformat(),
                "updates": updates_info,
            },
            subtype=MessageType.html,
        )
        fm = FastMail(get_email_config())
        # This task runs in a worker thread (FastAPI runs sync background
        # tasks in a thread pool), which has no event loop of its own
        asyncio.run(
            fm.send_message(
                message=message, template_name="handicap_update_report.html"
            )
        )

    return updates_info


def recalculate_hole_results(
    *, session: Session, year: int = 2022, dry_run: bool = False
):
    """
    Recalculates hole results for any rounds played in the given year.

    If a discrepancy is found between the (new) calculated values and the
    (old) database values, the database is updated.

    Based on error from early 2022 season in adjusted gross calculation.

    Parameters
    ----------
    session : Session
        database session
    year : int, optional
        year for rounds played to be analyzed and corrected
        Default: 2022
    dry_run : bool, optional
        if true, does not commit changes to database records
        Default: False

    """
    logger.info(f"Recalculating hole results for {year} season")
    ahs = APLHandicapSystem()
    round_data = db_rounds.get_rounds_with_golfer_links_since(
        session, datetime(year, 1, 1, tzinfo=timezone.utc)
    )
    logger.info(f"Analyzing {len(round_data)} rounds")
    round_error_counter = 0
    for round_db, round_golfer_link_db, golfer_db in round_data:
        hole_results_db = db_rounds.get_hole_result_records(session, round_db.id)
        error_found_in_round = False
        for hole_result_db in hole_results_db:
            hole_db = hole_result_db.hole
            score = rounds_service.score_hole(
                ahs,
                par=hole_db.par,
                stroke_index=hole_db.stroke_index,
                gross_score=hole_result_db.gross_score,
                playing_handicap=round_golfer_link_db.playing_handicap,
            )
            handicap_strokes = score.handicap_strokes
            adj_gross_score = score.adjusted_gross_score
            net_score = score.net_score
            if (
                (handicap_strokes != hole_result_db.handicap_strokes)
                or (adj_gross_score != hole_result_db.adjusted_gross_score)
                or (net_score != hole_result_db.net_score)
            ):
                if not error_found_in_round:
                    logger.info(
                        f"Golfer: {golfer_db.name}, Date: {round_db.date_played}, Course Handicap: {round_golfer_link_db.playing_handicap}"
                    )
                    error_found_in_round = True
                    round_error_counter += 1
                logger.info(
                    f"Hole #{hole_db.number}: Par={hole_db.par}, SI={hole_db.stroke_index}, HS={handicap_strokes}, Gross={hole_result_db.gross_score}, Old AG={hole_result_db.adjusted_gross_score}, New AG={adj_gross_score}"
                )
                if not dry_run:
                    db_rounds.update_hole_result(
                        session,
                        hole_result_db.id,
                        HoleResultUpdate(
                            handicap_strokes=handicap_strokes,
                            adjusted_gross_score=adj_gross_score,
                            net_score=net_score,
                        ),
                    )
            if error_found_in_round and not dry_run:
                db_rounds.update_round(
                    session,
                    round_db.id,
                    RoundUpdate(date_updated=datetime.now(timezone.utc)),
                )
    if not dry_run:
        session.commit()  # save all corrections at once
    logger.info(f"Corrected errors in {round_error_counter} rounds")


def default_update_end(now: datetime) -> datetime:
    """The weekly update's end date: the Monday after the most recent Sunday
    (today, if it's Sunday)."""
    sunday_current = now - timedelta(days=(now.weekday() + 1) % 7)
    return sunday_current + timedelta(days=1)


# --- Qualifying scores ---------------------------------------------------------------


def get_qualifying_score(session: Session, qualifying_score_id: int) -> QualifyingScore:
    """Raises NotFoundError if the qualifying score doesn't exist."""
    qualifying_score_db = db_handicaps.get_qualifying_score(
        session, qualifying_score_id
    )
    if not qualifying_score_db:
        raise NotFoundError("Qualifying score not found")
    return qualifying_score_db


def _save_qualifying_scores(
    session: Session,
    golfer: Golfer,
    scores: list[QualifyingScoreCreate],
    handicap_system: APLHandicapSystem | APLLegacyHandicapSystem,
) -> list[QualifyingScore]:
    """Saves the scores and, once the golfer has more than one, sets their
    handicap index from them, in one commit."""
    scores_db = [db_handicaps.create_qualifying_score(session, s) for s in scores]

    qualifying_scores_db = db_handicaps.get_qualifying_scores_for_golfer(
        session, golfer.id
    )
    if len(qualifying_scores_db) > 1:
        db_golfers.update_golfer(
            session,
            golfer.id,
            GolferUpdate(
                handicap_index=handicap_system.compute_handicap_index(
                    record=[score.score_differential for score in qualifying_scores_db]
                ),
                handicap_index_updated=datetime.now(timezone.utc),
            ),
        )

    session.commit()
    for score_db in scores_db:
        session.refresh(score_db)
    return scores_db


def _get_golfer(session: Session, golfer_id: int) -> Golfer:
    golfer_db = db_golfers.get_by_id(session, golfer_id)
    if not golfer_db:
        raise NotFoundError(f"Golfer (id={golfer_id}) not found")
    return golfer_db


def preview_qualifying_round(
    session: Session, round_input: QualifyingRoundInput
) -> QualifyingRoundPreview:
    """Scores a qualifying round without saving it (#437): each hole counts at
    most par + 5, and the differential uses the handicap system for the year
    played. The date is stored as midnight Eastern. Raises NotFoundError for a
    missing golfer."""
    _get_golfer(session, round_input.golfer_id)
    handicap_system = get_handicap_system_for_year(round_input.date_played.year)
    holes = []
    for number, hole in enumerate(round_input.holes, start=1):
        max_score = handicap_system.compute_qualifying_hole_maximum_score(hole.par)
        holes.append(
            QualifyingHolePreview(
                number=number,
                par=hole.par,
                gross_score=hole.gross_score,
                adjusted_gross_score=min(hole.gross_score, max_score),
                max_score=max_score,
            )
        )
    adjusted = sum(h.adjusted_gross_score for h in holes)
    return QualifyingRoundPreview(
        golfer_id=round_input.golfer_id,
        year=round_input.date_played.year,
        date_played=league_midnight(round_input.date_played),
        tee_par=sum(h.par for h in holes),
        gross_score=sum(h.gross_score for h in holes),
        adjusted_gross_score=adjusted,
        score_differential=float(
            handicap_system.compute_score_differential(
                rating=round_input.tee_rating,
                slope=round_input.tee_slope,
                score=adjusted,
            )
        ),
        holes=holes,
    )


def create_qualifying_round(
    session: Session, round_input: QualifyingRoundInput
) -> QualifyingScore:
    """Saves a qualifying round scored as in preview_qualifying_round, and
    updates the golfer's index once they have more than one qualifying score.
    Raises NotFoundError for a missing golfer."""
    preview = preview_qualifying_round(session, round_input)
    (score_db,) = _save_qualifying_scores(
        session,
        _get_golfer(session, round_input.golfer_id),
        [
            QualifyingScoreCreate(
                golfer_id=round_input.golfer_id,
                year=preview.year,
                type=QualifyingScoreType.QUALIFYING_ROUND,
                score_differential=preview.score_differential,
                date_updated=datetime.now(timezone.utc),
                date_played=preview.date_played,
                course_name=round_input.course_name,
                track_name=round_input.track_name,
                tee_name=round_input.tee_name,
                tee_gender=round_input.tee_gender,
                tee_par=preview.tee_par,
                tee_rating=round_input.tee_rating,
                tee_slope=round_input.tee_slope,
                gross_score=preview.gross_score,
                adjusted_gross_score=preview.adjusted_gross_score,
                comment=round_input.comment,
            )
        ],
        get_handicap_system_for_year(preview.year),
    )
    return score_db


def create_official_index_scores(
    session: Session, index_input: OfficialHandicapIndexInput
) -> list[QualifyingScore]:
    """Saves an official handicap index as two qualifying scores of half the
    index each, and sets the golfer's index from their qualifying scores, in
    one commit (#437). Raises NotFoundError for a missing golfer."""
    golfer_db = _get_golfer(session, index_input.golfer_id)
    year = index_input.date_played.year
    score = QualifyingScoreCreate(
        golfer_id=golfer_db.id,
        year=year,
        type=QualifyingScoreType.OFFICIAL_HANDICAP_INDEX,
        score_differential=index_input.handicap_index / 2,
        date_updated=datetime.now(timezone.utc),
        date_played=league_midnight(index_input.date_played),
        comment=index_input.comment,
    )
    return _save_qualifying_scores(
        session, golfer_db, [score, score], get_handicap_system_for_year(year)
    )


def delete_qualifying_score(session: Session, qualifying_score_id: int) -> None:
    """Raises NotFoundError if the qualifying score doesn't exist."""
    if db_handicaps.delete_qualifying_score(session, qualifying_score_id) is None:
        raise NotFoundError("Qualifying score not found")
    session.commit()


def get_latest_handicap_index(session: Session, golfer_id: int) -> float | None:
    """The golfer's most recent recorded handicap index.

    Raises NotFoundError if the golfer has no handicap history.
    """
    history = db_handicaps.get_handicap_history_for_golfer(
        session=session, golfer_id=golfer_id
    )
    if len(history) == 0:
        raise NotFoundError("No handicap history found for golfer")
    return history[-1].handicap_index


# --- Playing handicaps ---------------------------------------------------------------

# Most golfers one playing-handicap request covers (a foursome, or a team)
MAX_PLAYING_HANDICAP_GOLFERS = 8


def handicap_index_for_round(golfer: Golfer, date_played: datetime) -> float | None:
    """The handicap index a golfer plays a round with (#431, D3).

    For now the golfer's stored index, which is what the frontend has always
    used. D3 calls for the weekly snapshot for the week played: it replaces
    this when the weekly handicap update is reworked.
    """
    return golfer.handicap_index


def playing_handicap_on_tee(
    golfer: Golfer,
    tee: Tee,
    holes: list[Hole],
    date_played: datetime,
    allowance: float = 1.0,
) -> int | None:
    """The golfer's playing handicap on the tee (#431, D2), or None without a
    handicap index. Par is the total of the tee's holes."""
    return get_handicap_system_for_year(date_played.year).compute_playing_handicap(
        par=sum(hole.par for hole in holes),
        rating=tee.rating,
        slope=tee.slope,
        handicap_index=handicap_index_for_round(golfer, date_played),
        allowance=allowance,
    )


def golfer_playing_info(
    golfer: Golfer,
    tee: Tee,
    holes: list[Hole],
    date_played: datetime,
    allowance: float = 1.0,
) -> GolferPlayingHandicap:
    """The golfer's index and playing handicap on the tee, with handicap
    strokes and maximum strokes on each hole (in the order given). Without an
    index, the golfer gets no strokes."""
    playing_handicap = playing_handicap_on_tee(
        golfer, tee, holes, date_played, allowance=allowance
    )
    return GolferPlayingHandicap(
        golfer_id=golfer.id,
        golfer_name=golfer.name,
        handicap_index=handicap_index_for_round(golfer, date_played),
        playing_handicap=playing_handicap,
        holes=hole_playing_info(holes, playing_handicap, date_played),
    )


def hole_playing_info(
    holes: list[Hole], playing_handicap: int | None, date_played: datetime
) -> list[HolePlayingInfo]:
    """Each hole's handicap strokes and maximum strokes for a playing
    handicap (no strokes for None), in the order given."""
    handicap_system = get_handicap_system_for_year(date_played.year)
    hole_info = []
    for hole in holes:
        strokes = (
            handicap_system.compute_hole_handicap_strokes(
                hole.stroke_index, playing_handicap
            )
            if playing_handicap is not None
            else 0
        )
        hole_info.append(
            HolePlayingInfo(
                hole_id=hole.id,
                number=hole.number,
                par=hole.par,
                stroke_index=hole.stroke_index,
                handicap_strokes=strokes,
                max_strokes=handicap_system.compute_hole_maximum_strokes(
                    hole.par, strokes
                ),
            )
        )
    return hole_info


def preview_scorecard(
    session: Session, preview_input: ScorecardPreviewInput
) -> ScorecardPreview:
    """Playing handicaps and strokes for one to four golfers from anywhere in
    the league, each on their own tee, for a printed card (#489). Uses the
    rules of a match: a golfer's strokes as in golfer_playing_info, and with
    sides, each side's strokes on each hole from the difference of the sides'
    summed playing handicaps, on side A's first golfer's stroke indexes. A
    playing handicap given replaces the calculated one, which is returned too.
    Saves nothing and returns no contact details.

    Raises NotFoundError for a missing golfer or tee, and ValidationError for a
    golfer twice, tees on different tracks, or sides not given to everyone or
    leaving one empty.
    """
    entries = preview_input.golfers
    golfer_ids = [entry.golfer_id for entry in entries]
    if len(set(golfer_ids)) != len(golfer_ids):
        raise ValidationError("Each golfer can be on the card once")
    sides = [entry.side for entry in entries]
    if any(sides):
        if not all(sides):
            raise ValidationError("Give every golfer a side, or none")
        if set(sides) != {"A", "B"}:
            raise ValidationError("Each side needs at least one golfer")

    date_played = preview_input.date_played
    golfers = []
    track_ids = set()
    for entry in entries:
        golfer_db = db_golfers.get_by_id(session, entry.golfer_id)
        if golfer_db is None:
            raise NotFoundError(f"Golfer (id={entry.golfer_id}) not found")
        tee_db = db_courses.get_tee(session, entry.tee_id)
        if tee_db is None:
            raise NotFoundError(f"Tee (id={entry.tee_id}) not found")
        track_ids.add(tee_db.track_id)
        holes = sorted(
            db_courses.get_holes_by_tee_id(session, tee_db.id), key=lambda h: h.number
        )
        info = golfer_playing_info(golfer_db, tee_db, holes, date_played)
        used = (
            entry.playing_handicap
            if entry.playing_handicap is not None
            else info.playing_handicap
        )
        golfers.append(
            ScorecardPreviewGolfer(
                **info.model_dump(exclude={"playing_handicap", "holes"}),
                playing_handicap=used,
                holes=hole_playing_info(holes, used, date_played),
                tee_id=tee_db.id,
                tee_name=tee_db.name,
                side=entry.side,
                calculated_playing_handicap=info.playing_handicap,
            )
        )
    if len(track_ids) > 1:
        raise ValidationError("Every golfer on a card plays the same nine")

    side_holes = []
    if any(sides):
        side_a = [g for g in golfers if g.side == "A"]
        side_b = [g for g in golfers if g.side == "B"]
        handicap_system = get_handicap_system_for_year(date_played.year)
        for hole in side_a[0].holes:
            a_strokes, b_strokes = (
                handicap_system.compute_match_team_hole_handicap_strokes(
                    stroke_index=hole.stroke_index,
                    team_course_handicaps=[g.playing_handicap or 0 for g in side_a],
                    opponent_course_handicaps=[g.playing_handicap or 0 for g in side_b],
                )
            )
            side_holes.append(
                ScorecardSideHole(
                    number=hole.number,
                    side_a_strokes=a_strokes,
                    side_b_strokes=b_strokes,
                )
            )
    return ScorecardPreview(
        date_played=date_played,
        track_id=track_ids.pop(),
        golfers=golfers,
        side_holes=side_holes,
    )


def get_playing_handicaps(
    session: Session,
    tee_id: int,
    golfer_ids: list[int],
    date_played: datetime,
    allowance: float = 1.0,
) -> TeePlayingHandicaps:
    """Playing handicaps, handicap strokes and maximum strokes for each hole,
    for golfers on a tee: what a blank scorecard needs.

    Raises NotFoundError for a missing tee or golfer, and ValidationError for
    no golfers or too many.
    """
    if not golfer_ids or len(golfer_ids) > MAX_PLAYING_HANDICAP_GOLFERS:
        raise ValidationError(
            f"Give 1 to {MAX_PLAYING_HANDICAP_GOLFERS} golfers, not {len(golfer_ids)}"
        )
    tee_db = db_courses.get_tee(session, tee_id)
    if tee_db is None:
        raise NotFoundError(f"Tee (id={tee_id}) not found")
    holes = sorted(
        db_courses.get_holes_by_tee_id(session, tee_id), key=lambda h: h.number
    )

    golfers_db = []
    for golfer_id in golfer_ids:
        golfer_db = db_golfers.get_by_id(session, golfer_id)
        if golfer_db is None:
            raise NotFoundError(f"Golfer (id={golfer_id}) not found")
        golfers_db.append(golfer_db)

    golfers = [
        golfer_playing_info(golfer_db, tee_db, holes, date_played, allowance)
        for golfer_db in golfers_db
    ]
    return TeePlayingHandicaps(
        tee_id=tee_db.id,
        tee_name=tee_db.name,
        par=sum(hole.par for hole in holes),
        rating=tee_db.rating,
        slope=tee_db.slope,
        date_played=date_played,
        allowance=allowance,
        golfers=golfers,
    )
