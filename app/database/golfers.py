from sqlalchemy import union
from sqlmodel import Session, select

from app.models.composite import GolferTeamData
from app.models.division import Division
from app.models.flight import Flight
from app.models.flight_division_link import FlightDivisionLink
from app.models.flight_team_link import FlightTeamLink
from app.models.golfer import Golfer, GolferCreate, GolferUpdate
from app.models.match import Match
from app.models.match_round_link import MatchRoundLink
from app.models.payment import LeagueDuesPayment
from app.models.round import Round, ScoringType
from app.models.round_golfer_link import RoundGolferLink
from app.models.team import Team
from app.models.team_golfer_link import TeamGolferLink, TeamRole
from app.models.tournament import Tournament
from app.models.tournament_division_link import TournamentDivisionLink
from app.models.tournament_team_link import TournamentTeamLink


def get_individual_rounds(session: Session, golfer_id: int) -> list[Round]:
    """The individual-scoring rounds the golfer played, oldest first."""
    return session.exec(
        select(Round)
        .join(RoundGolferLink, onclause=RoundGolferLink.round_id == Round.id)
        .where(RoundGolferLink.golfer_id == golfer_id)
        .where(Round.scoring_type == ScoringType.INDIVIDUAL)
        .order_by(Round.date_played, Round.id)
    ).all()


def get_by_id(session: Session, golfer_id: int) -> Golfer | None:
    """Get a golfer by ID from the database."""
    return session.get(Golfer, golfer_id)


def update_golfer(
    session: Session, golfer_id: int, golfer_update: GolferUpdate
) -> Golfer | None:
    """Update golfer information in the database.

    Parameters
    ----------
    session : Session
        Database session.
    golfer_id : int
        ID of golfer to update.
    golfer_update : GolferUpdate
        Data model containing fields to update.

    Returns
    -------
    Golfer | None
        Updated Golfer instance, or None if golfer not found.
    """
    golfer_db = get_by_id(session, golfer_id)
    if golfer_db is None:
        return None

    update_data = golfer_update.model_dump(exclude_unset=True)
    for key, value in update_data.items():
        setattr(golfer_db, key, value)

    session.add(golfer_db)
    session.flush()
    session.refresh(golfer_db)
    return golfer_db


def create_golfer(session: Session, golfer: GolferCreate) -> Golfer:
    """Create a new golfer in the database."""
    golfer_db = Golfer.model_validate(golfer)
    session.add(golfer_db)
    session.flush()
    session.refresh(golfer_db)
    return golfer_db


def delete_golfer(session: Session, golfer_id: int) -> Golfer | None:
    """Delete a golfer from the database by ID."""
    golfer_db = get_by_id(session, golfer_id)
    if golfer_db is None:
        return None
    session.delete(golfer_db)
    session.flush()
    return golfer_db


def get_all(session: Session) -> list[Golfer]:
    """Retrieve all golfers from the database."""
    return list(session.exec(select(Golfer)).all())


def get_active_ids(session: Session, year: int) -> set[int]:
    """Golfers active in a season (#485): on a flight or tournament team's
    roster (not as a substitute), with league dues paid (any type, a waived fee
    too), or with a round in a flight match. One query, whatever the number of
    golfers.

    A substitute's team link doesn't count: golfers who sign up as substitutes
    get one before playing. Their match rounds do.
    """
    on_flight_roster = (
        select(TeamGolferLink.golfer_id)
        .join(FlightTeamLink, FlightTeamLink.team_id == TeamGolferLink.team_id)
        .join(Flight, Flight.id == FlightTeamLink.flight_id)
        .where(Flight.year == year, TeamGolferLink.role != TeamRole.SUBSTITUTE)
    )
    on_tournament_roster = (
        select(TeamGolferLink.golfer_id)
        .join(TournamentTeamLink, TournamentTeamLink.team_id == TeamGolferLink.team_id)
        .join(Tournament, Tournament.id == TournamentTeamLink.tournament_id)
        .where(Tournament.year == year, TeamGolferLink.role != TeamRole.SUBSTITUTE)
    )
    paid_dues = select(LeagueDuesPayment.golfer_id).where(
        LeagueDuesPayment.year == year,
        LeagueDuesPayment.is_paid == True,  # noqa: E712
    )
    played_a_match = (
        select(RoundGolferLink.golfer_id)
        .join(MatchRoundLink, MatchRoundLink.round_id == RoundGolferLink.round_id)
        .join(Match, Match.id == MatchRoundLink.match_id)
        .join(Flight, Flight.id == Match.flight_id)
        .where(Flight.year == year)
    )
    query = union(on_flight_roster, on_tournament_roster, paid_dues, played_a_match)
    return {golfer_id for (golfer_id,) in session.exec(query).all()}


def get_ids(session: Session, offset: int = 0, limit: int = 100) -> list[int]:
    """Retrieve paginated list of golfer IDs."""
    return list(session.exec(select(Golfer.id).offset(offset).limit(limit)).all())


def get_golfer_year_joined(session: Session, golfer_id: int) -> int | None:
    """Determines year golfer joined league based on oldest round in database."""
    oldest_round_date = session.exec(
        select(Round.date_played)
        .join(RoundGolferLink, onclause=RoundGolferLink.round_id == Round.id)
        .where(RoundGolferLink.golfer_id == golfer_id)
        .order_by(Round.date_played)
        .limit(1)
    ).one_or_none()
    if not oldest_round_date:
        return None
    return oldest_round_date.year


def get_by_ids(session: Session, golfer_ids: list[int]) -> list[Golfer]:
    """The golfers with the given ids (in database order)."""
    return list(session.exec(select(Golfer).where(Golfer.id.in_(golfer_ids))).all())


def get_golfer_team_data(
    session: Session, golfer_ids: list[int], year: int | None = None
) -> list[GolferTeamData]:
    """Retrieves team golfer data for the given golfers."""
    if year:  # filter results by year
        flight_team_data = session.exec(
            select(TeamGolferLink, Team, Golfer, Division, Flight)
            .join(Team, onclause=TeamGolferLink.team_id == Team.id)
            .join(Golfer, onclause=TeamGolferLink.golfer_id == Golfer.id)
            .join(Division, onclause=TeamGolferLink.division_id == Division.id)
            .join(
                FlightDivisionLink,
                onclause=FlightDivisionLink.division_id == Division.id,
            )
            .join(Flight, onclause=FlightDivisionLink.flight_id == Flight.id)
            .where(Flight.year == year)
            .where(TeamGolferLink.golfer_id.in_(golfer_ids))
        ).all()
        tournament_team_data = session.exec(
            select(TeamGolferLink, Team, Golfer, Division, Tournament)
            .join(Team, onclause=TeamGolferLink.team_id == Team.id)
            .join(Golfer, onclause=TeamGolferLink.golfer_id == Golfer.id)
            .join(Division, onclause=TeamGolferLink.division_id == Division.id)
            .join(
                TournamentDivisionLink,
                onclause=TournamentDivisionLink.division_id == Division.id,
            )
            .join(
                Tournament,
                onclause=TournamentDivisionLink.tournament_id == Tournament.id,
            )
            .where(Tournament.year == year)
            .where(TeamGolferLink.golfer_id.in_(golfer_ids))
        ).all()
    else:  # no filtering
        flight_team_data = session.exec(
            select(TeamGolferLink, Team, Golfer, Division, Flight)
            .join(Team, onclause=TeamGolferLink.team_id == Team.id)
            .join(Golfer, onclause=TeamGolferLink.golfer_id == Golfer.id)
            .join(Division, onclause=TeamGolferLink.division_id == Division.id)
            .join(
                FlightDivisionLink,
                onclause=FlightDivisionLink.division_id == Division.id,
            )
            .join(Flight, onclause=FlightDivisionLink.flight_id == Flight.id)
            .where(TeamGolferLink.golfer_id.in_(golfer_ids))
        ).all()
        tournament_team_data = session.exec(
            select(TeamGolferLink, Team, Golfer, Division, Tournament)
            .join(Team, onclause=TeamGolferLink.team_id == Team.id)
            .join(Golfer, onclause=TeamGolferLink.golfer_id == Golfer.id)
            .join(Division, onclause=TeamGolferLink.division_id == Division.id)
            .join(
                TournamentDivisionLink,
                onclause=TournamentDivisionLink.division_id == Division.id,
            )
            .join(
                Tournament,
                onclause=TournamentDivisionLink.tournament_id == Tournament.id,
            )
            .where(TeamGolferLink.golfer_id.in_(golfer_ids))
        ).all()
    golfer_team_data = [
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
        for team_golfer_link, team, golfer, division, flight in flight_team_data
    ]
    golfer_team_data.extend(
        [
            GolferTeamData(
                team_id=team_golfer_link.team_id,
                golfer_id=golfer.id,
                golfer_name=golfer.name,
                golfer_email=golfer.email,
                tournament_id=tournament.id,
                tournament_name=tournament.name,
                division_id=division.id,
                division_name=division.name,
                team_name=team.name,
                role=team_golfer_link.role,
                year=tournament.year,
                handicap_index=golfer.handicap_index,
                handicap_index_updated=(
                    golfer.handicap_index_updated.astimezone()
                    .replace(microsecond=0)
                    .isoformat()
                    if golfer.handicap_index_updated
                    else None
                ),
            )
            for team_golfer_link, team, golfer, division, tournament in tournament_team_data
        ]
    )
    return golfer_team_data
