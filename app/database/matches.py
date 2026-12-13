from sqlalchemy.orm import aliased
from sqlmodel import Session, or_, select

from app.database import rounds as db_rounds
from app.models.flight import Flight
from app.models.match import Match, MatchCreate, MatchData, MatchUpdate
from app.models.team import Team


def get_matches_by_ids(session: Session, match_ids: list[int]) -> list[MatchData]:
    """
    Retrieves match data for the given matches, including round results.

    Parameters
    ----------
    session : Session
        database session
    match_ids : list of integers
        match identifiers

    Returns
    -------
    match_data : list of MatchData
        match data for the given matches, sorted by week

    """
    home_team = aliased(Team)
    away_team = aliased(Team)
    match_query_data = session.exec(
        select(Match, Flight, home_team, away_team)
        .join(Flight, onclause=Match.flight_id == Flight.id)
        .join(home_team, onclause=Match.home_team_id == home_team.id)
        .join(away_team, onclause=Match.away_team_id == away_team.id)
        .where(Match.id.in_(match_ids))
    ).all()
    match_data = [
        MatchData(
            match_id=match.id,
            home_team_id=match.home_team_id,
            home_team_name=home_team.name,
            away_team_id=match.away_team_id,
            away_team_name=away_team.name,
            flight_name=flight.name,
            week=match.week,
            home_score=match.home_score,
            away_score=match.away_score,
        )
        for match, flight, home_team, away_team in match_query_data
    ]

    # Sort matches by week
    match_data.sort(key=lambda m: m.week)

    # Get round data for selected matches
    round_data = db_rounds.get_rounds_for_matches(
        session=session, match_ids=[m.match_id for m in match_data]
    )

    # Add round data to match data and return
    for m in match_data:
        m.rounds = [r for r in round_data if r.match_id == m.match_id]
    return match_data


def get_matches_for_teams(session: Session, team_ids: list[int]) -> list[MatchData]:
    """
    Retrieves match data for the given teams.

    Parameters
    ----------
    session : Session
        database session
    team_ids : list of integers
        team identifiers

    Returns
    -------
    match_data : list of MatchData
        matches played by the given teams

    """
    match_ids = session.exec(
        select(Match.id).where(
            or_(Match.home_team_id.in_(team_ids), Match.away_team_id.in_(team_ids))
        )
    ).all()
    return get_matches_by_ids(session=session, match_ids=match_ids)


def get_match_ids(
    session: Session, team_id: int | None = None, offset: int = 0, limit: int = 100
) -> list[int]:
    if team_id:  # limit to specific team
        query = select(Match.id).where(
            or_(Match.home_team_id == team_id, Match.away_team_id == team_id)
        )
    else:
        query = select(Match.id)
    return list(session.exec(query.offset(offset).limit(limit)).all())


def get_match_ids_for_year(session: Session, year: int) -> list[int]:
    """Ids of the matches in the given year's flights."""
    return list(
        session.exec(
            select(Match.id)
            .join(Flight, onclause=Match.flight_id == Flight.id)
            .where(Flight.year == year)
            .order_by(Match.id)
        ).all()
    )


def get_match(session: Session, match_id: int) -> Match | None:
    return session.get(Match, match_id)


def create_match(session: Session, match: MatchCreate) -> Match:
    match_db = Match.model_validate(match)
    session.add(match_db)
    session.flush()
    session.refresh(match_db)
    return match_db


def update_match(session: Session, match_id: int, match: MatchUpdate) -> Match | None:
    match_db = get_match(session, match_id)
    if match_db is None:
        return None
    for key, value in match.model_dump(exclude_unset=True).items():
        setattr(match_db, key, value)
    session.add(match_db)
    session.flush()
    session.refresh(match_db)
    return match_db


def delete_match(session: Session, match_id: int) -> Match | None:
    match_db = get_match(session, match_id)
    if match_db is None:
        return None
    session.delete(match_db)
    session.flush()
    return match_db


def get_matches_for_flight(session: Session, flight_id: int) -> list[Match]:
    return list(session.exec(select(Match).where(Match.flight_id == flight_id)).all())


def find_match_between(
    session: Session, flight_id: int, week: int, team_id: int, opponent_team_id: int
) -> Match | None:
    """The match between two teams in a flight week, whichever team is at home."""
    return session.exec(
        select(Match)
        .where(Match.flight_id == flight_id)
        .where(Match.week == week)
        .where(
            ((Match.home_team_id == team_id) & (Match.away_team_id == opponent_team_id))
            | (Match.home_team_id == opponent_team_id) & (Match.away_team_id == team_id)
        )
    ).one_or_none()
