from datetime import datetime, timezone

from sqlmodel import Session, asc, select

from app.database import courses as db_courses
from app.models.course import Course
from app.models.golfer import Golfer
from app.models.hole import Hole
from app.models.hole_result import (
    HoleResult,
    HoleResultCreate,
    HoleResultData,
    HoleResultUpdate,
)
from app.models.match_round_link import MatchRoundLink
from app.models.round import Round, RoundResults, RoundSummary, RoundType, RoundUpdate
from app.models.round_golfer_link import RoundGolferLink
from app.models.team import Team
from app.models.team_golfer_link import TeamGolferLink
from app.models.tee import Tee
from app.models.tournament import Tournament
from app.models.tournament_round_link import TournamentRoundLink
from app.models.tournament_team_link import TournamentTeamLink
from app.models.track import Track
from app.utilities.apl_handicap_system import APLHandicapSystem
from app.utilities.apl_legacy_handicap_system import APLLegacyHandicapSystem
from app.utilities.handicap_system import HandicapSystem


def get_rounds_by_id(session: Session, round_ids: list[int]) -> list[Round]:
    """Get rounds from database with given identifiers.

    Round is just metadata about the round (e.g. where/when it was played), not scoring.

    Parameters
    ----------
    session (`Session`): Database session.
    round_ids (list[int]): Round identifiers to query.

    Returns
    -------
    list[`Round`]: Rounds from database.
    """
    return list(session.exec(select(Round).where(Round.id.in_(round_ids))).all())


def get_golfer_data_for_round(
    session: Session, round_id: int
) -> list[tuple[RoundGolferLink, Golfer]]:
    """Gets golfer data for a given round.

    Golfer data includes metadata aboue that golfer as well as specific data for that round, e.g. playing handicap.

    Parameters
    ----------
    session (`Session`): Database session.
    round_id (int): Round identifier to query.

    Returns
    -------
    list[tuple[Golfer, RoundGolferLink]]: Golfer data for this round.
    """
    return list(
        session.exec(
            select(RoundGolferLink, Golfer)
            .join(Golfer, onclause=Golfer.id == RoundGolferLink.golfer_id)
            .where(RoundGolferLink.round_id == round_id)
        ).all()
    )


def get_hole_results_for_rounds(
    session: Session, round_ids: list[int]
) -> list[HoleResultData]:
    """Gets hole result data for the given rounds.

    Parameters
    ----------
    session (`Session`): Database session.
    round_id (list[int]): Round identifiers to query.

    Returns
    -------
    list[HoleResultData]: Hole results for the given rounds.
    """
    # TODO: Simplify using HoleResultRead* classes
    hole_query_data = session.exec(
        select(HoleResult, Hole)
        .join(Hole)
        .where(HoleResult.round_id.in_(round_ids))
        .order_by(asc(HoleResult.round_id), asc(Hole.number))
    )
    return [
        HoleResultData(
            hole_result_id=hole_result.id,
            round_id=hole_result.round_id,
            hole_id=hole_result.hole_id,
            number=hole.number,
            par=hole.par,
            yardage=hole.yardage,
            stroke_index=hole.stroke_index,
            handicap_strokes=hole_result.handicap_strokes,
            gross_score=hole_result.gross_score,
            adjusted_gross_score=hole_result.adjusted_gross_score,
            net_score=hole_result.net_score,
        )
        for hole_result, hole in hole_query_data
    ]


def get_round_results_by_id(
    session: Session,
    round_ids: list[int],
    handicap_system: HandicapSystem | None = None,
) -> list[RoundResults]:
    """Get round results from database by given identifiers.

    Round results includes metadata about round as well as scoring and golfer information.

    Parameters
    ----------
    session (`Session`): Database session.
    round_ids (list[int]): Round identifiers.
    handicap_system (`HandicapSystem`, optional): Handicap system to use for computing hole results.
        Default: `APLLegacyHandicapSystem`.

    Returns
    -------
    list[`RoundResults`]: Round results from database.
    """
    if handicap_system is None:
        handicap_system = APLLegacyHandicapSystem()
    rounds_db = get_rounds_by_id(session=session, round_ids=round_ids)

    course_data_db = {
        round_db.id: db_courses.get_course_data_by_tee_id(
            session=session, tee_id=round_db.tee_id
        )
        for round_db in rounds_db
    }

    golfer_data_db = {
        round_db.id: get_golfer_data_for_round(session=session, round_id=round_db.id)
        for round_db in rounds_db
    }

    hole_results_db = get_hole_results_for_rounds(session=session, round_ids=round_ids)

    round_results: list[RoundResults] = []
    for round_db in rounds_db:
        if round_db.id not in course_data_db or round_db.id not in golfer_data_db:
            continue

        course_db, track_db, tee_db, _ = course_data_db[round_db.id]

        round_hole_results_db = [
            h for h in hole_results_db if h.round_id == round_db.id
        ]
        gross_score = sum([h.gross_score for h in round_hole_results_db])
        adjusted_gross_score = sum(
            [h.adjusted_gross_score for h in round_hole_results_db]
        )
        net_score = sum([h.net_score for h in round_hole_results_db])
        score_differential = handicap_system.compute_score_differential(
            tee_db.rating, tee_db.slope, adjusted_gross_score
        )

        for round_golfer_link_db, golfer_db in golfer_data_db[round_db.id]:
            round_results.append(
                RoundResults(
                    round_id=round_db.id,
                    round_type=round_db.type,
                    date_played=round_db.date_played,
                    date_updated=round_db.date_updated,
                    golfer_id=round_golfer_link_db.golfer_id,
                    golfer_name=golfer_db.name,
                    golfer_playing_handicap=round_golfer_link_db.playing_handicap,
                    course_id=course_db.id,
                    course_name=course_db.name,
                    track_id=track_db.id,
                    track_name=track_db.name,
                    tee_id=tee_db.id,
                    tee_name=tee_db.name,
                    tee_gender=tee_db.gender,
                    tee_par=tee_db.par,
                    tee_rating=tee_db.rating,
                    tee_slope=tee_db.slope,
                    tee_color=tee_db.color if tee_db.color else "none",
                    holes=round_hole_results_db,
                    gross_score=gross_score,
                    adjusted_gross_score=adjusted_gross_score,
                    net_score=net_score,
                    score_differential=score_differential,
                )
            )

    return round_results


def get_flight_rounds(session: Session, round_ids: list[int]) -> list[RoundResults]:
    """
    Retrieves round data for the given flight-play rounds, including results.

    Parameters
    ----------
    session : Session
        database session
    round_ids : list of integers
        round identifiers

    Returns
    -------
    round_data : list of RoundResults
        round results for the given rounds

    """
    round_query_data = session.exec(
        select(Round, MatchRoundLink, RoundGolferLink, Golfer, Course, Track, Tee, Team)
        .join(MatchRoundLink, onclause=MatchRoundLink.round_id == Round.id)
        .join(RoundGolferLink, onclause=RoundGolferLink.round_id == Round.id)
        .join(Tee)
        .join(Track)
        .join(Course)
        .join(Golfer, onclause=Golfer.id == RoundGolferLink.golfer_id)
        .join(Team, onclause=Team.id == MatchRoundLink.team_id)
        .where(Round.id.in_(round_ids))
    )
    round_data = [
        RoundResults(
            round_id=round.id,
            match_id=match_round_link.match_id,
            team_id=team.id,
            round_type=round.type,
            date_played=round.date_played,
            date_updated=round.date_updated,
            golfer_id=round_golfer_link.golfer_id,
            golfer_name=golfer.name,
            golfer_playing_handicap=round_golfer_link.playing_handicap,
            team_name=team.name,
            course_id=course.id,
            course_name=course.name,
            track_id=track.id,
            track_name=track.name,
            tee_id=tee.id,
            tee_name=tee.name,
            tee_gender=tee.gender,
            tee_par=tee.par,
            tee_rating=tee.rating,
            tee_slope=tee.slope,
            tee_color=tee.color if tee.color else "none",
        )
        for round, match_round_link, round_golfer_link, golfer, course, track, tee, team in round_query_data
    ]

    # Query hole data for selected rounds
    hole_result_data = get_hole_results_for_rounds(
        session=session, round_ids=[r.round_id for r in round_data]
    )

    # Add hole data to round data and return
    ahs = APLLegacyHandicapSystem()
    for r in round_data:
        r.holes = [h for h in hole_result_data if h.round_id == r.round_id]
        r.tee_par = sum([h.par for h in r.holes])
        r.gross_score = sum([h.gross_score for h in r.holes])
        r.adjusted_gross_score = sum([h.adjusted_gross_score for h in r.holes])
        r.net_score = sum([h.net_score for h in r.holes])
        r.score_differential = ahs.compute_score_differential(
            r.tee_rating, r.tee_slope, r.adjusted_gross_score
        )
    return round_data


def get_rounds_for_matches(
    session: Session, match_ids: list[int]
) -> list[RoundResults]:
    """
    Retrieves round data for the given matches.

    Parameters
    ----------
    session : Session
        database session
    match_ids : list of integers
        match identifiers

    Returns
    -------
    round_data : list of RoundResults
        rounds played for the given matches

    """
    round_ids = session.exec(
        select(Round.id)
        .join(MatchRoundLink, onclause=MatchRoundLink.round_id == Round.id)
        .where(MatchRoundLink.match_id.in_(match_ids))
    ).all()
    return get_flight_rounds(session=session, round_ids=round_ids)


def get_tournament_rounds(
    session: Session,
    tournament_id: int,
    round_ids: list[int],
    golfer_id: int | None = None,
) -> list[RoundResults]:
    """
    Retrieves round data for the given tournament-play rounds, including results.

    Parameters
    ----------
    session : Session
        database session
    tournament_id : integer
        tournament identifier
    round_ids : list of integers
        round identifiers
    golfer_id : int, optional
        golfer identifier

    Returns
    -------
    round_data : list of RoundResults
        round results for the given rounds

    """
    query = (
        select(Round, RoundGolferLink, Golfer, TeamGolferLink, Team, Course, Track, Tee)
        .join(RoundGolferLink, onclause=RoundGolferLink.round_id == Round.id)
        .join(Golfer, onclause=Golfer.id == RoundGolferLink.golfer_id)
        .join(TeamGolferLink, onclause=TeamGolferLink.golfer_id == Golfer.id)
        .join(Team, onclause=Team.id == TeamGolferLink.team_id)
        .join(TournamentTeamLink, onclause=TournamentTeamLink.team_id == Team.id)
        .join(TournamentRoundLink, onclause=TournamentRoundLink.round_id == Round.id)
        .join(Tee)
        .join(Track)
        .join(Course)
        .where(Round.id.in_(round_ids))
        .where(TournamentTeamLink.tournament_id == tournament_id)
    )
    if golfer_id is not None:
        query = query.where(RoundGolferLink.golfer_id == golfer_id)

    round_query_data = session.exec(query).all()
    round_data = [
        RoundResults(
            round_id=round.id,
            match_id=None,  # TODO: remove match_id from RoundResults
            team_id=team.id,
            round_type=round.type,
            date_played=round.date_played,
            date_updated=round.date_updated,
            golfer_id=round_golfer_link.golfer_id,
            golfer_name=golfer.name,
            golfer_playing_handicap=round_golfer_link.playing_handicap,
            role=team_golfer_link.role,
            team_name=team.name,
            course_id=course.id,
            course_name=course.name,
            track_id=track.id,
            track_name=track.name,
            tee_id=tee.id,
            tee_name=tee.name,
            tee_gender=tee.gender,
            tee_par=tee.par,
            tee_rating=tee.rating,
            tee_slope=tee.slope,
            tee_color=tee.color if tee.color else "none",
        )
        for round, round_golfer_link, golfer, team_golfer_link, team, course, track, tee in round_query_data
    ]

    # Query hole data for selected rounds
    hole_result_data = get_hole_results_for_rounds(
        session=session, round_ids=[r.round_id for r in round_data]
    )

    # Add hole data to round data and return
    ahs = APLLegacyHandicapSystem()
    for r in round_data:
        r.holes = [h for h in hole_result_data if h.round_id == r.round_id]
        r.tee_par = sum([h.par for h in r.holes])
        r.gross_score = sum([h.gross_score for h in r.holes])
        r.adjusted_gross_score = sum([h.adjusted_gross_score for h in r.holes])
        r.net_score = sum([h.net_score for h in r.holes])
        r.score_differential = ahs.compute_score_differential(
            r.tee_rating, r.tee_slope, r.adjusted_gross_score
        )
    return round_data


def get_rounds_for_tournament(
    session: Session, tournament_id: int
) -> list[RoundResults]:
    """
    Retrieves round data for the given tournament.

    Parameters
    ----------
    session : Session
        database session
    tournament_id : integer
        tournament identifier

    Returns
    -------
    round_data : list of RoundResults
        rounds played for the given tournament

    """
    round_ids = session.exec(
        select(Round.id)
        .join(TournamentRoundLink, onclause=TournamentRoundLink.round_id == Round.id)
        .where(TournamentRoundLink.tournament_id == tournament_id)
    ).all()
    return get_tournament_rounds(
        session=session, tournament_id=tournament_id, round_ids=round_ids
    )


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


def get_tournament_round_golfer_links(
    session: Session, tournament_id: int, tee_id: int, golfer_ids: list[int]
) -> list[RoundGolferLink]:
    """The golfer links of the tournament's rounds on a tee that include any of
    the given golfers: every golfer of each such round, not only those given."""
    round_ids = (
        select(RoundGolferLink.round_id)
        .join(Round, onclause=Round.id == RoundGolferLink.round_id)
        .join(TournamentRoundLink, onclause=TournamentRoundLink.round_id == Round.id)
        .where(TournamentRoundLink.tournament_id == tournament_id)
        .where(Round.tee_id == tee_id)
        .where(RoundGolferLink.golfer_id.in_(golfer_ids))
    )
    return list(
        session.exec(
            select(RoundGolferLink)
            .where(RoundGolferLink.round_id.in_(round_ids))
            .order_by(RoundGolferLink.round_id, RoundGolferLink.golfer_id)
        ).all()
    )


def create_round(session: Session, round_db: Round) -> Round:
    session.add(round_db)
    session.flush()
    session.refresh(round_db)
    return round_db


def add_round_to_tournament(
    session: Session, tournament_id: int, round_id: int
) -> TournamentRoundLink:
    link = TournamentRoundLink(tournament_id=tournament_id, round_id=round_id)
    session.add(link)
    session.flush()
    return link


def add_round_golfer(
    session: Session, round_id: int, golfer_id: int, playing_handicap: int | None
) -> RoundGolferLink:
    link = RoundGolferLink(
        round_id=round_id, golfer_id=golfer_id, playing_handicap=playing_handicap
    )
    session.add(link)
    session.flush()
    return link


def add_hole_result(session: Session, hole_result: HoleResult) -> HoleResult:
    session.add(hole_result)
    session.flush()
    return hole_result


def find_match_rounds(session: Session, match_id: int) -> list[Round]:
    """Rounds already recorded for a match."""
    return list(
        session.exec(
            select(Round)
            .join(MatchRoundLink, onclause=MatchRoundLink.round_id == Round.id)
            .where(MatchRoundLink.match_id == match_id)
        ).all()
    )


def add_round_to_match(
    session: Session, match_id: int, round_id: int, team_id: int
) -> MatchRoundLink:
    link = MatchRoundLink(match_id=match_id, round_id=round_id, team_id=team_id)
    session.add(link)
    session.flush()
    return link


def get_round_ids_and_types(
    session: Session, golfer_id: int | None = None, year: int | None = None
) -> list[tuple[int, RoundType]]:
    """Ids and types of rounds, optionally for one golfer and/or year."""
    query = select(Round.id, Round.type)
    if golfer_id:
        query = query.join(
            RoundGolferLink, onclause=RoundGolferLink.round_id == Round.id
        ).where(RoundGolferLink.golfer_id == golfer_id)
    if year:
        query = query.where(
            Round.date_played >= datetime(year, 1, 1, tzinfo=timezone.utc)
        ).where(Round.date_played < datetime(year + 1, 1, 1, tzinfo=timezone.utc))
    return list(session.exec(query).all())


def get_tournament_id_for_round(session: Session, round_id: int) -> int:
    """Raises `sqlalchemy.exc.NoResultFound` if the round isn't in a tournament."""
    return session.exec(
        select(Tournament.id)
        .join(
            TournamentRoundLink,
            onclause=TournamentRoundLink.tournament_id == Tournament.id,
        )
        .where(TournamentRoundLink.round_id == round_id)
    ).one()


def get_round(session: Session, round_id: int) -> Round | None:
    return session.get(Round, round_id)


def update_round(session: Session, round_id: int, round: RoundUpdate) -> Round | None:
    round_db = get_round(session, round_id)
    if round_db is None:
        return None
    for key, value in round.model_dump(exclude_unset=True).items():
        setattr(round_db, key, value)
    session.add(round_db)
    session.flush()
    session.refresh(round_db)
    return round_db


def delete_round(session: Session, round_id: int) -> Round | None:
    """Deletes a round with its hole results and golfer/match/tournament links."""
    round_db = get_round(session, round_id)
    if round_db is None:
        return None
    for model in (HoleResult, RoundGolferLink, MatchRoundLink, TournamentRoundLink):
        for row in session.exec(select(model).where(model.round_id == round_id)).all():
            session.delete(row)
    session.flush()
    # Reload relationships so the links deleted above aren't deleted again
    session.expire(round_db)
    session.delete(round_db)
    session.flush()
    return round_db


def get_hole_results(
    session: Session, offset: int = 0, limit: int = 100
) -> list[HoleResult]:
    return list(session.exec(select(HoleResult).offset(offset).limit(limit)).all())


def get_hole_result(session: Session, hole_result_id: int) -> HoleResult | None:
    return session.get(HoleResult, hole_result_id)


def create_hole_result(session: Session, hole_result: HoleResultCreate) -> HoleResult:
    return add_hole_result(session, HoleResult.model_validate(hole_result))


def update_hole_result(
    session: Session, hole_result_id: int, hole_result: HoleResultUpdate
) -> HoleResult | None:
    hole_result_db = get_hole_result(session, hole_result_id)
    if hole_result_db is None:
        return None
    for key, value in hole_result.model_dump(exclude_unset=True).items():
        setattr(hole_result_db, key, value)
    session.add(hole_result_db)
    session.flush()
    session.refresh(hole_result_db)
    return hole_result_db


def delete_hole_result(session: Session, hole_result_id: int) -> HoleResult | None:
    hole_result_db = get_hole_result(session, hole_result_id)
    if hole_result_db is None:
        return None
    session.delete(hole_result_db)
    session.flush()
    return hole_result_db


def get_round_golfer_links(session: Session, round_id: int) -> list[RoundGolferLink]:
    return list(
        session.exec(
            select(RoundGolferLink).where(RoundGolferLink.round_id == round_id)
        ).all()
    )


def replace_round_golfer(
    session: Session, link: RoundGolferLink, golfer_id: int
) -> RoundGolferLink:
    """Assigns a round to another golfer, keeping the playing handicap."""
    session.delete(link)
    new_link = RoundGolferLink(
        round_id=link.round_id,
        golfer_id=golfer_id,
        playing_handicap=link.playing_handicap,
    )
    session.add(new_link)
    session.flush()
    return new_link


def set_round_golfer_playing_handicap(
    session: Session, link: RoundGolferLink, playing_handicap: int
) -> RoundGolferLink:
    link.playing_handicap = playing_handicap
    session.add(link)
    session.flush()
    return link


def get_rounds_with_golfer_links_since(
    session: Session, min_date: datetime, max_date: datetime | None = None
) -> list[tuple[Round, RoundGolferLink, Golfer]]:
    """Rounds played on or after min_date (and before max_date, if given), one
    row for each golfer in the round."""
    query = (
        select(Round, RoundGolferLink, Golfer)
        .join(RoundGolferLink, onclause=RoundGolferLink.round_id == Round.id)
        .join(Golfer, onclause=Golfer.id == RoundGolferLink.golfer_id)
        .where(Round.date_played >= min_date)
    )
    if max_date is not None:
        query = query.where(Round.date_played < max_date)
    return list(session.exec(query).all())


def get_hole_result_records(session: Session, round_id: int) -> list[HoleResult]:
    """Hole result rows for a round (see get_hole_results_for_rounds for data)."""
    return list(
        session.exec(select(HoleResult).where(HoleResult.round_id == round_id)).all()
    )


def get_hole_results_by_round(
    session: Session, round_ids: list[int]
) -> dict[int, list[HoleResultData]]:
    """Hole results for the given rounds in one query, keyed by round id (in hole
    order). Rounds without hole results are missing from the result."""
    if not round_ids:
        return {}
    by_round: dict[int, list[HoleResultData]] = {}
    for hole in get_hole_results_for_rounds(session=session, round_ids=round_ids):
        by_round.setdefault(hole.round_id, []).append(hole)
    return by_round
