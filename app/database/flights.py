from sqlalchemy.orm import aliased
from sqlmodel import Session, select

from app.database import divisions as db_divisions
from app.database.exceptions import NotFoundError
from app.models.composite import (
    FlightData,
    FlightTeamReadWithGolfers,
    GolferTeamData,
)
from app.models.course import Course
from app.models.division import Division, DivisionData, FlightDivision
from app.models.flight import (
    Flight,
    FlightCreate,
    FlightFreeAgent,
    FlightFreeAgentGolfer,
    FlightGolfer,
    FlightGolferStatistics,
    FlightInfo,
    FlightStandings,
    FlightStandingsTeam,
    FlightStatistics,
    FlightTeam,
)
from app.models.flight_division_link import FlightDivisionLink
from app.models.flight_team_link import FlightTeamLink
from app.models.golfer import Golfer
from app.models.hole import Hole
from app.models.hole_result import HoleResult
from app.models.match import Match, MatchSummary
from app.models.match_round_link import MatchRoundLink
from app.models.round import Round
from app.models.round_golfer_link import RoundGolferLink
from app.models.substitute import Substitute
from app.models.team import Team
from app.models.team_golfer_link import TeamGolferLink, TeamRole
from app.models.tee import Tee
from app.models.track import Track


def get_ids(session: Session, year: int | None = None) -> list[int]:
    query = select(Flight.id)
    if year:
        query = query.where(Flight.year == year)
    return session.exec(query.order_by(Flight.id)).all()


def get_by_id(session: Session, flight_id: int) -> Flight | None:
    return session.get(Flight, flight_id)


def get_info(session: Session, flight_id: int) -> FlightInfo:
    flight = session.exec(select(Flight).where(Flight.id == flight_id)).one()
    teams = get_teams(session=session, flight_id=flight_id)
    course = session.exec(
        select(Course).where(Course.id == flight.course_id)
    ).one_or_none()
    return FlightInfo(
        id=flight.id,
        year=flight.year,
        name=flight.name,
        course=course.name if course is not None else None,
        address=course.address if course is not None else None,
        phone=course.phone if course is not None else None,
        logo_url=flight.logo_url,
        secretary=flight.secretary,
        secretary_email=flight.secretary_email,
        signup_start_date=flight.signup_start_date.astimezone()
        .replace(microsecond=0)
        .isoformat(),
        signup_stop_date=flight.signup_stop_date.astimezone()
        .replace(microsecond=0)
        .isoformat(),
        start_date=flight.start_date.astimezone().replace(microsecond=0).isoformat(),
        weeks=flight.weeks,
        tee_times=flight.tee_times,
        num_teams=len(teams),
    )


def get_divisions(session: Session, flight_id: int) -> list[FlightDivision]:
    primary_track = aliased(Track)
    primary_tee = aliased(Tee)
    secondary_track = aliased(Track)
    secondary_tee = aliased(Tee)
    division_query_data = session.exec(
        select(
            Division,
            FlightDivisionLink,
            primary_tee,
            primary_track,
            secondary_tee,
            secondary_track,
        )
        .join(
            FlightDivisionLink, onclause=FlightDivisionLink.division_id == Division.id
        )
        .join(primary_tee, onclause=Division.primary_tee_id == primary_tee.id)
        .join(primary_track, onclause=primary_tee.track_id == primary_track.id)
        .join(secondary_tee, onclause=Division.secondary_tee_id == secondary_tee.id)
        .join(secondary_track, onclause=secondary_tee.track_id == secondary_track.id)
        .where(FlightDivisionLink.flight_id == flight_id)
    )
    return [
        FlightDivision(
            id=division.id,
            flight_id=flight_division_link.flight_id,
            name=division.name,
            gender=division.gender,
            primary_track_id=primary_track_db.id,
            primary_track_name=primary_track_db.name,
            primary_tee_id=primary_tee_db.id,
            primary_tee_name=primary_tee_db.name,
            primary_tee_par=primary_tee_db.par,
            primary_tee_rating=primary_tee_db.rating,
            primary_tee_slope=primary_tee_db.slope,
            secondary_track_id=secondary_track_db.id,
            secondary_track_name=secondary_track_db.name,
            secondary_tee_id=secondary_tee_db.id,
            secondary_tee_name=secondary_tee_db.name,
            secondary_tee_par=secondary_tee_db.par,
            secondary_tee_rating=secondary_tee_db.rating,
            secondary_tee_slope=secondary_tee_db.slope,
        )
        for division, flight_division_link, primary_tee_db, primary_track_db, secondary_tee_db, secondary_track_db in division_query_data
    ]


def get_teams(session: Session, flight_id: int) -> list[FlightTeam]:
    results = session.exec(
        select(Team, Golfer, TeamGolferLink, Division)
        .join(FlightTeamLink, onclause=FlightTeamLink.team_id == Team.id)
        .join(TeamGolferLink, onclause=TeamGolferLink.team_id == Team.id)
        .join(Golfer, onclause=Golfer.id == TeamGolferLink.golfer_id)
        .join(Division, onclause=Division.id == TeamGolferLink.division_id)
        .where(FlightTeamLink.flight_id == flight_id)
    ).all()
    teams: dict[int, FlightTeam] = {}

    for team, golfer, teamgolferlink, division in results:
        if team.id not in teams:
            teams[team.id] = FlightTeam(
                flight_id=flight_id, team_id=team.id, name=team.name
            )
        teams[team.id].golfers.append(
            FlightGolfer(
                golfer_id=golfer.id,
                name=golfer.name,
                role=teamgolferlink.role,
                division=division.name,
                handicap_index=golfer.handicap_index,
                email=golfer.email,
            )
        )

    for team in teams.values():
        team.golfers.sort(key=lambda g: g.role)

    return sorted(teams.values(), key=lambda t: t.team_id)


def get_substitutes(session: Session, flight_id: int) -> list[FlightGolfer]:
    results = session.exec(
        select(Golfer, Division)
        .join(Substitute, onclause=Substitute.golfer_id == Golfer.id)
        .join(Division, onclause=Division.id == Substitute.division_id)
        .where(Substitute.flight_id == flight_id)
    ).all()

    substitutes = [
        FlightGolfer(
            golfer_id=golfer.id,
            name=golfer.name,
            role=TeamRole.SUBSTITUTE,
            division=division.name,
            handicap_index=golfer.handicap_index,
            email=golfer.email,
        )
        for golfer, division in results
    ]

    return sorted(substitutes, key=lambda s: s.name)


def get_free_agents(session: Session, flight_id: int) -> list[FlightFreeAgentGolfer]:
    results = session.exec(
        select(Golfer, Division, FlightFreeAgent)
        .join(FlightFreeAgent, onclause=FlightFreeAgent.golfer_id == Golfer.id)
        .join(Division, onclause=Division.id == FlightFreeAgent.division_id)
        .where(FlightFreeAgent.flight_id == flight_id)
    ).all()

    free_agents = [
        FlightFreeAgentGolfer(
            golfer_id=golfer.id,
            name=golfer.name,
            role=TeamRole.SUBSTITUTE,
            division=division.name,
            email=golfer.email,
            cadence=free_agent.cadence,
        )
        for golfer, division, free_agent in results
    ]

    return sorted(free_agents, key=lambda s: s.name)


def get_match_summaries(session: Session, flight_id: int) -> list[MatchSummary]:
    flight_name = session.exec(select(Flight.name).where(Flight.id == flight_id)).one()
    team_map = {
        team.team_id: team for team in get_teams(session=session, flight_id=flight_id)
    }
    matches = session.exec(select(Match).where(Match.flight_id == flight_id)).all()

    match_summaries = [
        MatchSummary(
            match_id=match.id,
            home_team_id=match.home_team_id,
            home_team_name=team_map[match.home_team_id].name,
            away_team_id=match.away_team_id,
            away_team_name=team_map[match.away_team_id].name,
            flight_name=flight_name,
            week=match.week,
            home_score=match.home_score,
            away_score=match.away_score,
        )
        for match in matches
    ]
    match_summaries.sort(key=lambda m: m.week)

    return match_summaries


def get_standings(session: Session, flight_id: int) -> FlightStandings:
    matches = get_match_summaries(session=session, flight_id=flight_id)

    team_data_map: dict[int, FlightStandingsTeam] = {}
    for match in matches:
        if match.home_score is None or match.away_score is None:
            continue

        if match.home_team_id not in team_data_map:
            team_data_map[match.home_team_id] = FlightStandingsTeam(
                team_id=match.home_team_id, team_name=match.home_team_name
            )
        team_data_map[match.home_team_id].matches_played += 1
        team_data_map[match.home_team_id].points_won += match.home_score
        team_data_map[match.home_team_id].avg_points = (
            team_data_map[match.home_team_id].points_won
            / team_data_map[match.home_team_id].matches_played
        )

        if match.away_team_id not in team_data_map:
            team_data_map[match.away_team_id] = FlightStandingsTeam(
                team_id=match.away_team_id, team_name=match.away_team_name
            )
        team_data_map[match.away_team_id].matches_played += 1
        team_data_map[match.away_team_id].points_won += match.away_score
        team_data_map[match.away_team_id].avg_points = (
            team_data_map[match.away_team_id].points_won
            / team_data_map[match.away_team_id].matches_played
        )

    team_data = sorted(team_data_map.values(), key=lambda t: t.avg_points, reverse=True)

    # TODO: Implement tie-breaks

    for idx, team in enumerate(team_data):
        if idx > 0 and team.avg_points == team_data[idx - 1].avg_points:
            team.position = team_data[idx - 1].position
            continue

        if (
            idx < len(team_data) - 1
            and team.avg_points == team_data[idx + 1].avg_points
        ):
            team.position = f"T{idx + 1}"
            continue

        team.position = f"{idx + 1}"

    return FlightStandings(
        flight_id=flight_id,
        teams=team_data,
    )


def get_statistics(session: Session, flight_id: int) -> FlightStatistics:
    match_summaries = get_match_summaries(session=session, flight_id=flight_id)
    match_data = session.exec(
        select(Match, Round, Golfer, TeamGolferLink)
        .join(MatchRoundLink, onclause=MatchRoundLink.match_id == Match.id)
        .join(Round, onclause=Round.id == MatchRoundLink.round_id)
        .join(RoundGolferLink, onclause=RoundGolferLink.round_id == Round.id)
        .join(Golfer, onclause=Golfer.id == RoundGolferLink.golfer_id)
        .join(TeamGolferLink, onclause=TeamGolferLink.golfer_id == Golfer.id)
        .where(Match.id.in_((match.match_id for match in match_summaries)))
        .where(TeamGolferLink.team_id.in_((Match.home_team_id, Match.away_team_id)))
    ).all()

    flight_golfer_stats: dict[int, FlightGolferStatistics] = {}
    for match, match_round, match_golfer, match_tgl in match_data:
        if match_golfer.id not in flight_golfer_stats:
            flight_golfer_stats[match_golfer.id] = FlightGolferStatistics(
                golfer_id=match_golfer.id,
                golfer_name=match_golfer.name,
                golfer_team_id=match_tgl.team_id,
                golfer_team_role=match_tgl.role,
            )
        golfer_stats = flight_golfer_stats[match_golfer.id]

        golfer_stats.num_matches += 1
        golfer_stats.num_rounds += 1  # TODO: track repeat rounds

        points_won = 0
        if golfer_stats.golfer_team_id == match.home_team_id:
            points_won = match.home_score
        elif golfer_stats.golfer_team_id == match.away_team_id:
            points_won = match.away_score
        golfer_stats.points_won += points_won
        golfer_stats.avg_points_won += (
            points_won - golfer_stats.avg_points_won
        ) / golfer_stats.num_matches

        par = 0
        gross_score = 0
        net_score = 0

        round_data = session.exec(
            select(HoleResult, Hole)
            .join(Hole, onclause=Hole.id == HoleResult.hole_id)
            .where(HoleResult.round_id == match_round.id)
        ).all()
        for hole_result, hole in round_data:
            golfer_stats.num_holes += 1

            par += hole.par

            # Gross scoring (hole)
            gross_score += hole_result.gross_score

            if hole_result.gross_score <= 1:
                golfer_stats.gross_scoring.num_aces += 1
            elif hole_result.gross_score == (hole.par - 3):
                golfer_stats.gross_scoring.num_albatrosses += 1
            elif hole_result.gross_score == (hole.par - 2):
                golfer_stats.gross_scoring.num_eagles += 1
            elif hole_result.gross_score == (hole.par - 1):
                golfer_stats.gross_scoring.num_birdies += 1
            elif hole_result.gross_score == hole.par:
                golfer_stats.gross_scoring.num_pars += 1
            elif hole_result.gross_score == (hole.par + 1):
                golfer_stats.gross_scoring.num_bogeys += 1
            elif hole_result.gross_score == (hole.par + 2):
                golfer_stats.gross_scoring.num_double_bogeys += 1
            elif hole_result.gross_score > (hole.par + 2):
                golfer_stats.gross_scoring.num_others += 1

            # Gross scoring (hole)
            net_score += hole_result.net_score

            if hole_result.net_score <= 1:
                golfer_stats.net_scoring.num_aces += 1
            elif hole_result.net_score == (hole.par - 3):
                golfer_stats.net_scoring.num_albatrosses += 1
            elif hole_result.net_score == (hole.par - 2):
                golfer_stats.net_scoring.num_eagles += 1
            elif hole_result.net_score == (hole.par - 1):
                golfer_stats.net_scoring.num_birdies += 1
            elif hole_result.net_score == hole.par:
                golfer_stats.net_scoring.num_pars += 1
            elif hole_result.net_score == (hole.par + 1):
                golfer_stats.net_scoring.num_bogeys += 1
            elif hole_result.net_score == (hole.par + 2):
                golfer_stats.net_scoring.num_double_bogeys += 1
            elif hole_result.net_score > (hole.par + 2):
                golfer_stats.net_scoring.num_others += 1

            # Scoring by hole type
            if hole.par == 3:
                golfer_stats.num_par_3_holes += 1
                golfer_stats.gross_scoring.avg_par_3_score += (
                    hole_result.gross_score - golfer_stats.gross_scoring.avg_par_3_score
                ) / golfer_stats.num_par_3_holes
                golfer_stats.net_scoring.avg_par_3_score += (
                    hole_result.net_score - golfer_stats.net_scoring.avg_par_3_score
                ) / golfer_stats.num_par_3_holes
            elif hole.par == 4:
                golfer_stats.num_par_4_holes += 1
                golfer_stats.gross_scoring.avg_par_4_score += (
                    hole_result.gross_score - golfer_stats.gross_scoring.avg_par_4_score
                ) / golfer_stats.num_par_4_holes
                golfer_stats.net_scoring.avg_par_4_score += (
                    hole_result.net_score - golfer_stats.net_scoring.avg_par_4_score
                ) / golfer_stats.num_par_4_holes
            elif hole.par == 5:
                golfer_stats.num_par_5_holes += 1
                golfer_stats.gross_scoring.avg_par_5_score += (
                    hole_result.gross_score - golfer_stats.gross_scoring.avg_par_5_score
                ) / golfer_stats.num_par_5_holes
                golfer_stats.net_scoring.avg_par_5_score += (
                    hole_result.net_score - golfer_stats.net_scoring.avg_par_5_score
                ) / golfer_stats.num_par_5_holes

        # Gross scoring (round)
        golfer_stats.gross_scoring.avg_score += (
            gross_score - golfer_stats.gross_scoring.avg_score
        ) / golfer_stats.num_rounds
        golfer_stats.gross_scoring.avg_score_to_par += (
            (gross_score - par) - golfer_stats.gross_scoring.avg_score_to_par
        ) / golfer_stats.num_rounds

        # Net scoring (round)
        golfer_stats.net_scoring.avg_score += (
            net_score - golfer_stats.net_scoring.avg_score
        ) / golfer_stats.num_rounds
        golfer_stats.net_scoring.avg_score_to_par += (
            (net_score - par) - golfer_stats.net_scoring.avg_score_to_par
        ) / golfer_stats.num_rounds

    flight_stats = FlightStatistics(
        flight_id=flight_id, golfers=list(flight_golfer_stats.values())
    )
    flight_stats.golfers.sort(key=lambda g: g.gross_scoring.avg_score)

    return flight_stats


def get_team_link(session: Session, team_id: int) -> FlightTeamLink | None:
    return session.exec(
        select(FlightTeamLink).where(FlightTeamLink.team_id == team_id)
    ).one_or_none()


def get_flights(session: Session, flight_ids: list[int]) -> list[FlightData]:
    """
    Retrieves flight data from database.

    Parameters
    ----------
    session : Session
        database session
    flight_ids : list of integers
        flight identifiers

    Returns
    -------
    flight_data : list of FlightData
        flight data from database

    """
    # flight_query_data = session.exec(select(Flight, Course).join(Course).where(Flight.id.in_(flight_ids)).order_by(Flight.year))
    flights_db = session.exec(
        select(Flight).where(Flight.id.in_(flight_ids)).order_by(Flight.year)
    ).all()
    courses_db = session.exec(
        select(Course).where(
            Course.id.in_([flight_db.course_id for flight_db in flights_db])
        )
    ).all()
    flight_courses_db: list[Course] = []
    for flight_db in flights_db:
        flight_courses_db.append(
            [
                course_db
                for course_db in courses_db
                if course_db.id == flight_db.course_id
            ][0]
            if flight_db.course_id
            else None
        )
    return [
        FlightData(
            id=flight.id,
            year=flight.year,
            name=flight.name,
            logo_url=flight.logo_url,
            secretary=flight.secretary,
            secretary_email=flight.secretary_email,
            secretary_phone=flight.secretary_phone,
            signup_start_date=(
                flight.signup_start_date.astimezone().replace(microsecond=0).isoformat()
                if flight.signup_start_date
                else None
            ),
            signup_stop_date=(
                flight.signup_stop_date.astimezone().replace(microsecond=0).isoformat()
                if flight.signup_stop_date
                else None
            ),
            start_date=(
                flight.start_date.astimezone().replace(microsecond=0).isoformat()
                if flight.start_date
                else None
            ),
            weeks=flight.weeks,
            tee_times=flight.tee_times,
            locked=flight.locked,
            course_id=flight_courses_db[idx].id if flight_courses_db[idx] else None,
            course=flight_courses_db[idx].name if flight_courses_db[idx] else None,
        )
        for idx, flight in enumerate(flights_db)
    ]


def get_divisions_in_flights(
    session: Session, flight_ids: list[int]
) -> list[DivisionData]:
    """
    Retrieves division data for all divisions in the given flights.

    Parameters
    ----------
    session : Session
        database session
    flight_ids : list of integers
        flight identifiers

    Returns
    -------
    division_data : list of DivisionData
        division data for division in the given flights

    """
    primary_track = aliased(Track)
    primary_tee = aliased(Tee)
    secondary_track = aliased(Track)
    secondary_tee = aliased(Tee)
    division_query_data = session.exec(
        select(
            Division,
            FlightDivisionLink,
            primary_tee,
            primary_track,
            secondary_tee,
            secondary_track,
        )
        .join(
            FlightDivisionLink, onclause=FlightDivisionLink.division_id == Division.id
        )
        .join(primary_tee, onclause=Division.primary_tee_id == primary_tee.id)
        .join(primary_track, onclause=primary_tee.track_id == primary_track.id)
        .join(secondary_tee, onclause=Division.secondary_tee_id == secondary_tee.id)
        .join(secondary_track, onclause=secondary_tee.track_id == secondary_track.id)
        .where(FlightDivisionLink.flight_id.in_(flight_ids))
    )
    return [
        DivisionData(
            id=division.id,
            flight_id=flight_division_link.flight_id,
            name=division.name,
            gender=division.gender,
            primary_track_id=primary_track_db.id,
            primary_track_name=primary_track_db.name,
            primary_tee_id=primary_tee_db.id,
            primary_tee_name=primary_tee_db.name,
            primary_tee_par=primary_tee_db.par,
            primary_tee_rating=primary_tee_db.rating,
            primary_tee_slope=primary_tee_db.slope,
            secondary_track_id=secondary_track_db.id,
            secondary_track_name=secondary_track_db.name,
            secondary_tee_id=secondary_tee_db.id,
            secondary_tee_name=secondary_tee_db.name,
            secondary_tee_par=secondary_tee_db.par,
            secondary_tee_rating=secondary_tee_db.rating,
            secondary_tee_slope=secondary_tee_db.slope,
        )
        for division, flight_division_link, primary_tee_db, primary_track_db, secondary_tee_db, secondary_track_db in division_query_data
    ]


def get_teams_in_flights(
    session: Session, flight_ids: list[int]
) -> list[FlightTeamReadWithGolfers]:
    """
    Retrieves team data for all teams in the given flights.

    Parameters
    ----------
    session : Session
        database session
    flight_ids : list of integers
        flight identifiers

    Returns
    -------
    team_data : list of TeamReadWithData
        teams in the given flights

    """
    team_query_data = session.exec(
        select(Team.id, Team.name, Flight)
        .join(FlightTeamLink, onclause=FlightTeamLink.team_id == Team.id)
        .join(Flight, onclause=Flight.id == FlightTeamLink.flight_id)
        .where(Flight.id.in_(flight_ids))
    ).all()
    team_golfers = get_flight_team_golfers_for_teams(
        session=session,
        team_ids=(team_id for team_id, team_name, flight in team_query_data),
    )
    return [
        FlightTeamReadWithGolfers(
            id=team_id,
            flight_id=flight.id,
            name=team_name,
            golfers=[golfer for golfer in team_golfers if golfer.team_id == team_id],
        )
        for team_id, team_name, flight in team_query_data
    ]


def get_flight_team_golfers_for_teams(
    session: Session, team_ids: list[int]
) -> list[GolferTeamData]:
    """
    Retrieves team golfer data for the given teams.

    Parameters
    ----------
    session : Session
        database session
    team_ids : list of integers
        team identifiers

    Returns
    -------
    team_golfer_data : list of TeamGolferData
        team golfer data for golfers on the given teams

    """
    query_data = session.exec(
        select(TeamGolferLink, Team, Golfer, Division, Flight)
        .join(Team, onclause=TeamGolferLink.team_id == Team.id)
        .join(Golfer, onclause=TeamGolferLink.golfer_id == Golfer.id)
        .join(Division, onclause=TeamGolferLink.division_id == Division.id)
        .join(
            FlightDivisionLink, onclause=FlightDivisionLink.division_id == Division.id
        )
        .join(Flight, onclause=FlightDivisionLink.flight_id == Flight.id)
        .where(TeamGolferLink.team_id.in_(team_ids))
    )
    return [
        GolferTeamData(
            team_id=team_golfer_link.team_id,
            golfer_id=golfer.id,
            golfer_name=golfer.name,
            golfer_email=golfer.email,
            flight_id=flight.id,
            flight_name=flight.name,
            division_id=division.id,
            division_name=division.name,
            team_name=team.name,
            role=team_golfer_link.role,
            year=flight.year,
            handicap_index=golfer.handicap_index,
            handicap_index_updated=(
                golfer.handicap_index_updated.astimezone()
                .replace(microsecond=0)
                .isoformat()
                if golfer.handicap_index_updated
                else None
            ),
        )
        for team_golfer_link, team, golfer, division, flight in query_data
    ]


def delete_flight(session: Session, flight_id: int) -> Flight | None:
    flight_db = session.get(Flight, flight_id)
    if flight_db is None:
        return None
    session.delete(flight_db)
    session.flush()
    return flight_db


def upsert_flight(session: Session, flight_data: FlightCreate) -> Flight:
    """Creates a flight, or updates it if `flight_data.id` is set, with its divisions.

    Raises NotFoundError if the flight or a referenced division doesn't exist.
    """
    if flight_data.id is None:  # create new flight
        # Exclude divisions from initial validation
        flight_dict = flight_data.model_dump(exclude={"divisions"})
        flight_db = Flight.model_validate(flight_dict)
    else:  # update existing flight
        flight_db = session.get(Flight, flight_data.id)
        if not flight_db:
            raise NotFoundError(f"Flight (id={flight_data.id}) not found")
        flight_dict = flight_data.model_dump(exclude_unset=True, exclude={"divisions"})
        for key, value in flight_dict.items():
            setattr(flight_db, key, value)
    session.add(flight_db)
    session.flush()
    session.refresh(flight_db)

    if flight_data.divisions is not None:
        updated_divisions = []
        for division in flight_data.divisions:
            division_db = db_divisions.upsert_division(session, division)
            if division_db is None:
                raise NotFoundError(f"Division (id={division.id}) not found")
            updated_divisions.append(division_db)

        # Update the relationship - this manages the division link table
        flight_db.divisions = updated_divisions
        session.add(flight_db)
        session.flush()
        session.refresh(flight_db)

    return flight_db


def move_team_link(
    session: Session, team_link: FlightTeamLink, flight_id: int
) -> FlightTeamLink:
    """Moves a team to another flight by replacing its flight link."""
    session.delete(team_link)
    new_link = FlightTeamLink(flight_id=flight_id, team_id=team_link.team_id)
    session.add(new_link)
    session.flush()
    return new_link


def get_team_links(session: Session, flight_id: int) -> list[FlightTeamLink]:
    return list(
        session.exec(
            select(FlightTeamLink).where(FlightTeamLink.flight_id == flight_id)
        ).all()
    )
