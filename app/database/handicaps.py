from datetime import datetime

from sqlmodel import Session, desc, select

from app.database import rounds as db_rounds
from app.models.course import Course
from app.models.golfer import Golfer
from app.models.handicap import HandicapIndex, ScoringRecordRound
from app.models.hole_result import HoleResult
from app.models.qualifying_score import QualifyingScore, QualifyingScoreCreate
from app.models.round import Round, RoundSummary, RoundType, ScoringType
from app.models.round_golfer_link import RoundGolferLink
from app.models.tee import Tee
from app.models.track import Track
from app.utilities.apl_handicap_system import APLHandicapSystem
from app.utilities.apl_legacy_handicap_system import APLLegacyHandicapSystem


def get_handicap_system_for_year(
    year: int,
) -> APLHandicapSystem | APLLegacyHandicapSystem:
    """Gets relevant handicap system for a given year."""
    if year < 2022:
        return APLLegacyHandicapSystem()
    else:
        return APLHandicapSystem()


def get_handicap_history_for_golfer(
    session: Session, golfer_id: int
) -> list[HandicapIndex]:
    """Get handicap index history for a specific golfer.

    Parameters
    ----------
    session (`Session`): Database session.

    """
    return list(
        session.exec(
            select(HandicapIndex)
            .where(HandicapIndex.golfer_id == golfer_id)
            .order_by(HandicapIndex.date_posted, HandicapIndex.round_number)
        )
    )


def get_scoring_record_rounds_for_golfer(
    session: Session, golfer_id: int, year: int | None = None
) -> list[ScoringRecordRound]:
    """Gathers list of scoring record rounds for"""
    ahs = APLHandicapSystem()  # TODO: Inject? Determine by time range?

    scoring_record: list[ScoringRecordRound] = []

    golfer_db = session.get(Golfer, golfer_id)
    if golfer_db is None:
        return scoring_record

    # Qualifying scores
    quals_db = session.exec(
        select(QualifyingScore)
        .where(QualifyingScore.golfer_id == golfer_id)
        .order_by(QualifyingScore.date_played, QualifyingScore.id)
    ).all()

    for qual_db in quals_db:
        scoring_record.append(
            ScoringRecordRound(
                golfer_id=golfer_id,
                golfer_name=golfer_db.name,
                round_id=None,
                date_played=qual_db.date_played,
                round_type=RoundType.QUALIFYING,
                scoring_type=ScoringType.INDIVIDUAL,
                course_name=qual_db.course_name,
                track_name=qual_db.track_name,
                tee_name=qual_db.tee_name,
                tee_par=qual_db.tee_par,
                tee_rating=qual_db.tee_rating,
                tee_slope=qual_db.tee_slope,
                playing_handicap=None,
                gross_score=qual_db.gross_score,
                adjusted_gross_score=qual_db.adjusted_gross_score,
                net_score=None,
                score_differential=qual_db.score_differential,
                handicap_index=None,
            )
        )

    # Set handicap index on last qualifying score
    if len(scoring_record) > 0:
        scoring_record[-1].handicap_index = ahs.compute_handicap_index(
            record=[sr.score_differential for sr in scoring_record]
        )

    # League rounds
    round_data_db: list[tuple[Round, RoundGolferLink, Tee, Track, Course]] = (
        session.exec(
            select(Round, RoundGolferLink, Tee, Track, Course)
            .join(RoundGolferLink, onclause=RoundGolferLink.round_id == Round.id)
            .join(Tee, onclause=Tee.id == Round.tee_id)
            .join(Track, onclause=Track.id == Tee.track_id)
            .join(Course, onclause=Course.id == Track.course_id)
            .where(RoundGolferLink.golfer_id == golfer_id)
            .where(Round.scoring_type == ScoringType.INDIVIDUAL)
            .order_by(Round.date_played, Round.id)
        ).all()
    )

    for round_db, rgl_db, tee_db, track_db, course_db in round_data_db:
        hole_results_db = session.exec(
            select(HoleResult).where(HoleResult.round_id == round_db.id)
        ).all()

        gross_score = sum(hr_db.gross_score for hr_db in hole_results_db)
        adjusted_gross_score = sum(
            hr_db.adjusted_gross_score for hr_db in hole_results_db
        )
        net_score = sum(hr_db.net_score for hr_db in hole_results_db)

        score_differential = ahs.compute_score_differential(
            rating=tee_db.rating, slope=tee_db.slope, score=adjusted_gross_score
        )

        hcp_scoring_record = list(
            filter(lambda srr: srr.round_type != RoundType.QUALIFYING, scoring_record)
        )
        if len(hcp_scoring_record) < 1:  # include qualifying scores
            hcp_scoring_record = scoring_record

        # Note: only include up to prior 9 scores
        hcp_score_differentials = [
            srr.score_differential for srr in hcp_scoring_record[-9:]
        ]
        hcp_score_differentials.append(score_differential)

        scoring_record.append(
            ScoringRecordRound(
                golfer_id=golfer_id,
                golfer_name=golfer_db.name,
                round_id=round_db.id,
                date_played=round_db.date_played,
                round_type=round_db.type,
                scoring_type=round_db.scoring_type,
                course_name=course_db.name,
                track_name=track_db.name,
                tee_name=tee_db.name,
                tee_par=tee_db.par,
                tee_rating=tee_db.rating,
                tee_slope=tee_db.slope,
                playing_handicap=rgl_db.playing_handicap,
                gross_score=gross_score,
                adjusted_gross_score=adjusted_gross_score,
                net_score=net_score,
                score_differential=score_differential,
                handicap_index=ahs.compute_handicap_index(
                    record=hcp_score_differentials
                ),
            )
        )

    # Filter by year
    if year is None:
        return scoring_record
    scoring_record_year = list(
        filter(lambda srr: srr.date_played.year == year, scoring_record)
    )

    if len(scoring_record_year) < 10:  # ensure at least 10 rounds are shown
        scoring_record_limit = list(
            filter(lambda srr: srr.date_played.year <= year, scoring_record)
        )
        return scoring_record_limit[-10:]

    return scoring_record_year


def get_rounds_in_scoring_record(
    session: Session,
    golfer_id: int,
    min_date: datetime,
    max_date: datetime,
    limit: int | None = 20,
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
    rounds : list of RoundSummary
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
    round_summaries = db_rounds.get_round_summaries(
        session=session,
        round_ids=round_ids,
        use_legacy_handicapping=use_legacy_handicapping,
    )
    if len(round_summaries) < 2:  # include qualifying scores
        qualifying_scores_db = session.exec(
            select(QualifyingScore)
            .where(QualifyingScore.golfer_id == golfer_id)
            .where(QualifyingScore.year >= min_date.year)
        ).all()
        for qualifying_score_db in qualifying_scores_db:
            round_summaries.append(
                RoundSummary(
                    round_type=RoundType.QUALIFYING,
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


def get_qualifying_scores_with_golfers(
    session: Session, year: int
) -> list[tuple[QualifyingScore, Golfer]]:
    return list(
        session.exec(
            select(QualifyingScore, Golfer)
            .join(Golfer, onclause=Golfer.id == QualifyingScore.golfer_id)
            .where(QualifyingScore.year == year)
        ).all()
    )


def get_qualifying_scores_for_golfer(
    session: Session, golfer_id: int
) -> list[QualifyingScore]:
    return list(
        session.exec(
            select(QualifyingScore).where(QualifyingScore.golfer_id == golfer_id)
        ).all()
    )


def get_qualifying_score(
    session: Session, qualifying_score_id: int
) -> QualifyingScore | None:
    return session.get(QualifyingScore, qualifying_score_id)


def create_qualifying_score(
    session: Session, qualifying_score: QualifyingScoreCreate
) -> QualifyingScore:
    qualifying_score_db = QualifyingScore.model_validate(qualifying_score)
    session.add(qualifying_score_db)
    session.flush()
    session.refresh(qualifying_score_db)
    return qualifying_score_db


def delete_qualifying_score(
    session: Session, qualifying_score_id: int
) -> QualifyingScore | None:
    qualifying_score_db = get_qualifying_score(session, qualifying_score_id)
    if qualifying_score_db is None:
        return None
    session.delete(qualifying_score_db)
    session.flush()
    return qualifying_score_db
