from datetime import datetime, timedelta

from sqlmodel import Session, desc, select

from app.database.rounds import get_hole_results_for_rounds
from app.models.course import Course
from app.models.golfer import Golfer
from app.models.handicap import HandicapIndex, HandicapIndexData
from app.models.qualifying_score import QualifyingScore
from app.models.round import Round, RoundSummary, ScoringType
from app.models.round_golfer_link import RoundGolferLink
from app.models.tee import Tee
from app.models.track import Track
from app.utilities.apl_handicap_system import APLHandicapSystem
from app.utilities.apl_legacy_handicap_system import APLLegacyHandicapSystem


def get_round_summaries(
    session: Session, round_ids: list[int], use_legacy_handicapping: bool = False
) -> list[RoundSummary]:
    """ """
    if use_legacy_handicapping:
        handicap_system = APLLegacyHandicapSystem()
    else:
        handicap_system = APLHandicapSystem()

    round_query_data = session.exec(
        select(Round, RoundGolferLink, Golfer, Course, Track, Tee)
        .join(RoundGolferLink, onclause=RoundGolferLink.round_id == Round.id)
        .join(Golfer, onclause=Golfer.id == RoundGolferLink.golfer_id)
        .join(Tee)
        .join(Track)
        .join(Course)
        .where(Round.id.in_(round_ids))
    ).all()
    round_summaries = [
        RoundSummary(
            round_id=round.id,
            date_played=round.date_played,
            round_type=round.type,
            golfer_name=golfer.name,
            golfer_playing_handicap=round_golfer_link.playing_handicap,
            course_name=course.name,
            track_name=track.name,
            tee_name=tee.name,
            tee_gender=tee.gender,
            tee_par=tee.par,
            tee_rating=tee.rating,
            tee_slope=tee.slope,
            tee_color=tee.color if tee.color else "none",
        )
        for round, round_golfer_link, golfer, course, track, tee in round_query_data
    ]

    # Query hole data for selected rounds
    hole_result_data = get_hole_results_for_rounds(session=session, round_ids=round_ids)

    # Add hole data to round data and return
    for r in round_summaries:
        round_holes = [h for h in hole_result_data if h.round_id == r.round_id]
        r.tee_par = sum([h.par for h in round_holes])
        r.gross_score = sum([h.gross_score for h in round_holes])
        r.adjusted_gross_score = sum([h.adjusted_gross_score for h in round_holes])
        r.net_score = sum([h.net_score for h in round_holes])
        r.score_differential = handicap_system.compute_score_differential(
            r.tee_rating, r.tee_slope, r.adjusted_gross_score
        )
    return round_summaries


def get_rounds_in_scoring_record(
    session: Session,
    golfer_id: int,
    min_date: datetime,
    max_date: datetime,
    limit: int = 20,
    use_legacy_handicapping: bool = False,
) -> list[RoundSummary]:
    """
    Extracts round data for rounds in golfer's scoring record.

    Scoring record is used for calculating handicap index and includes the
    golfer's most recent rounds as of the given date.

    Parameters
    ----------
    session : Session
        database session
    golfer_id : int
        golfer identifier in database
    min_date: date
        earliest date allowed for rounds in this scoring record
    max_date : date
        latest date allowed for rounds in this scoring record
    limit : int, optional
        maximum rounds allowed in scoring record
        Default: 20
    use_legacy_handicapping : boolean, optional
        if true, uses APL legacy handicapping system
        Default: False

    Returns
    -------
    rounds : list of RoundResults
        round results for rounds in golfer's scoring record

    """
    round_ids = session.exec(
        select(Round.id)
        .join(RoundGolferLink, onclause=RoundGolferLink.round_id == Round.id)
        .where(RoundGolferLink.golfer_id == golfer_id)
        .where(Round.scoring_type == ScoringType.INDIVIDUAL)
        .where(Round.date_played >= min_date)
        .where(Round.date_played <= max_date)
        .order_by(desc(Round.date_played))
        .limit(limit)
    ).all()
    round_summaries = get_round_summaries(
        session=session,
        round_ids=round_ids,
        use_legacy_handicapping=use_legacy_handicapping,
    )
    if len(round_summaries) < 2:  # include qualifying scores
        qualifying_scores_db = session.exec(
            select(QualifyingScore)
            .where(QualifyingScore.golfer_id == golfer_id)
            .where(QualifyingScore.date_played >= min_date)
            .where(QualifyingScore.date_played <= max_date)
        ).all()
        for qualifying_score_db in qualifying_scores_db:
            round_summaries.append(
                RoundSummary(
                    date_played=qualifying_score_db.date_played,
                    date_updated=qualifying_score_db.date_updated,
                    course_name=f"Qualifying Score: {qualifying_score_db.course_name if qualifying_score_db.course_name is not None else qualifying_score_db.type}",
                    track_name=(
                        qualifying_score_db.track_name
                        if qualifying_score_db.track_name is not None
                        else None
                    ),
                    tee_name=(
                        qualifying_score_db.tee_name
                        if qualifying_score_db.tee_name is not None
                        else None
                    ),
                    tee_gender=(
                        qualifying_score_db.tee_gender
                        if qualifying_score_db.tee_gender is not None
                        else None
                    ),
                    tee_par=(
                        qualifying_score_db.tee_par
                        if qualifying_score_db.tee_par is not None
                        else None
                    ),
                    tee_rating=(
                        qualifying_score_db.tee_rating
                        if qualifying_score_db.tee_rating is not None
                        else None
                    ),
                    tee_slope=(
                        qualifying_score_db.tee_slope
                        if qualifying_score_db.tee_slope is not None
                        else None
                    ),
                    gross_score=(
                        qualifying_score_db.gross_score
                        if qualifying_score_db.gross_score is not None
                        else None
                    ),
                    adjusted_gross_score=(
                        qualifying_score_db.adjusted_gross_score
                        if qualifying_score_db.adjusted_gross_score is not None
                        else None
                    ),
                    score_differential=qualifying_score_db.score_differential,
                )
            )
    return sorted(
        round_summaries,
        key=lambda round_summary: round_summary.date_played,
        reverse=True,
    )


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
    min_date : datetime
        earliest date allowed for rounds in the scoring record
    max_date : datetime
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
    active_rounds = get_rounds_in_scoring_record(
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
    if datetime.today().date() > max_date.date():
        pending_rounds = get_rounds_in_scoring_record(
            session=session,
            golfer_id=golfer_id,
            min_date=max_date,
            max_date=datetime.today() + timedelta(days=1),
            limit=limit,
            use_legacy_handicapping=use_legacy_handicapping,
        )
        pending_record = [r.score_differential for r in pending_rounds]
        if len(pending_record) > 0:
            if len(pending_record) < limit:
                pending_record = pending_record + active_record
            if len(pending_record) > limit:
                pending_record = pending_record[:limit]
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


def get_golfer_handicap_index(session: Session, golfer_id: int) -> float:
    handicap = session.exec(
        select(HandicapIndex.handicap_index)
        .where(HandicapIndex.golfer_id == golfer_id)
        .order_by(Round.date_played)
        .limit(1)
    ).one_or_none()
    if handicap is None:
        return None
    return handicap.handicap_index
