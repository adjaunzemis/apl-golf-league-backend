from sqlmodel import Session, or_, select

from app.models.division import Division
from app.models.flight import Flight
from app.models.flight_team_link import FlightTeamLink
from app.models.golfer import Golfer, GolferTeamData
from app.models.match import Match
from app.models.team import Team
from app.models.team_golfer_link import TeamGolferLink, TeamRole
from app.models.tournament import Tournament
from app.models.tournament_team_link import TournamentTeamLink


def get_by_id(session: Session, team_id: int) -> Team | None:
    return session.get(Team, team_id)


def get_golfers(session: Session, team_id: int) -> list[GolferTeamData]:
    results_db = session.exec(
        select(Golfer, TeamGolferLink, Division)
        .join(TeamGolferLink, onclause=TeamGolferLink.golfer_id == Golfer.id)
        .join(Division, onclause=Division.id == TeamGolferLink.division_id)
        .where(TeamGolferLink.team_id == team_id)
    ).all()
    return [
        GolferTeamData(
            golfer_id=golfer_db.id,
            golfer_name=golfer_db.name,
            golfer_role=tgl_db.role,
            division_id=division_db.id,
            division_name=division_db.name,
        )
        for golfer_db, tgl_db, division_db in results_db
    ]


def get_matches(session: Session, team_id: int) -> list[Match]:
    return session.exec(
        select(Match).where(
            or_(Match.home_team_id == team_id, Match.away_team_id == team_id)
        )
    ).all()


def get_golfer_links(session: Session, team_id: int) -> list[TeamGolferLink]:
    return list(
        session.exec(
            select(TeamGolferLink).where(TeamGolferLink.team_id == team_id)
        ).all()
    )


def replace_golfer_link_division(
    session: Session, link: TeamGolferLink, division_id: int
) -> TeamGolferLink:
    """Moves a golfer on a team to another division, keeping their role.

    The new link has the same primary key (team_id, golfer_id) as the old one.
    Adding it and deleting the old one in a single flush lets SQLAlchemy turn
    the pair into an UPDATE, so don't flush between the two.
    """
    new_link = TeamGolferLink(
        team_id=link.team_id,
        golfer_id=link.golfer_id,
        role=link.role,
        division_id=division_id,
    )
    session.add(new_link)
    session.delete(link)
    session.flush()
    return new_link


def get_teams(session: Session, offset: int = 0, limit: int = 100) -> list[Team]:
    return list(session.exec(select(Team).offset(offset).limit(limit)).all())


def get_flight_id_for_team(session: Session, team_id: int) -> int | None:
    return session.exec(
        select(FlightTeamLink.flight_id).where(FlightTeamLink.team_id == team_id)
    ).one_or_none()


def get_tournament_id_for_team(session: Session, team_id: int) -> int | None:
    return session.exec(
        select(Tournament.id)
        .join(
            TournamentTeamLink,
            onclause=TournamentTeamLink.tournament_id == Tournament.id,
        )
        .where(TournamentTeamLink.team_id == team_id)
    ).one_or_none()


def find_flight_team_by_name(
    session: Session, flight_id: int, name: str, exclude_team_id: int | None = None
) -> Team | None:
    query = (
        select(Team)
        .join(FlightTeamLink, onclause=FlightTeamLink.team_id == Team.id)
        .join(Flight, onclause=Flight.id == FlightTeamLink.flight_id)
        .where(Flight.id == flight_id)
        .where(Team.name == name)
    )
    if exclude_team_id is not None:
        query = query.where(Team.id != exclude_team_id)
    return session.exec(query).one_or_none()


def find_tournament_team_by_name(
    session: Session, tournament_id: int, name: str, exclude_team_id: int | None = None
) -> Team | None:
    query = (
        select(Team)
        .join(TournamentTeamLink, onclause=TournamentTeamLink.team_id == Team.id)
        .join(Tournament, onclause=Tournament.id == TournamentTeamLink.tournament_id)
        .where(Tournament.id == tournament_id)
        .where(Team.name == name)
    )
    if exclude_team_id is not None:
        query = query.where(Team.id != exclude_team_id)
    return session.exec(query).one_or_none()


def get_golfer_ids_in_flight(
    session: Session, flight_id: int, exclude_team_id: int | None = None
) -> list[int]:
    """Golfers on teams in a flight, excluding substitutes."""
    query = (
        select(Golfer.id)
        .join(TeamGolferLink, onclause=TeamGolferLink.golfer_id == Golfer.id)
        .join(FlightTeamLink, onclause=FlightTeamLink.team_id == TeamGolferLink.team_id)
        .where(FlightTeamLink.flight_id == flight_id)
    )
    if exclude_team_id is not None:
        query = query.where(TeamGolferLink.team_id != exclude_team_id)
    query = query.where(TeamGolferLink.role != TeamRole.SUBSTITUTE)
    return list(session.exec(query).all())


def get_golfer_ids_in_tournament(
    session: Session, tournament_id: int, exclude_team_id: int | None = None
) -> list[int]:
    query = (
        select(Golfer.id)
        .join(TeamGolferLink, onclause=TeamGolferLink.golfer_id == Golfer.id)
        .join(
            TournamentTeamLink,
            onclause=TournamentTeamLink.team_id == TeamGolferLink.team_id,
        )
        .where(TournamentTeamLink.tournament_id == tournament_id)
    )
    if exclude_team_id is not None:
        query = query.where(TeamGolferLink.team_id != exclude_team_id)
    return list(session.exec(query).all())


def get_golfer_flight_team_links_in_year(
    session: Session, golfer_id: int, year: int, exclude_team_id: int
) -> list[TeamGolferLink]:
    """A golfer's links to other flight teams in the given year."""
    return list(
        session.exec(
            select(TeamGolferLink)
            .join(
                FlightTeamLink,
                onclause=FlightTeamLink.team_id == TeamGolferLink.team_id,
            )
            .join(Flight, onclause=Flight.id == FlightTeamLink.flight_id)
            .where(TeamGolferLink.golfer_id == golfer_id)
            .where(TeamGolferLink.team_id != exclude_team_id)
            .where(Flight.year == year)
        ).all()
    )


def create_team(session: Session, name: str) -> Team:
    team_db = Team(name=name)
    session.add(team_db)
    session.flush()
    session.refresh(team_db)
    return team_db


def rename_team(session: Session, team: Team, name: str) -> Team:
    team.name = name
    session.add(team)
    session.flush()
    return team


def delete_team(session: Session, team: Team) -> Team:
    # Reload relationships first: links removed earlier in this unit of work
    # (e.g. golfer links) would otherwise be deleted a second time.
    session.expire(team)
    session.delete(team)
    session.flush()
    return team


def add_team_to_flight(
    session: Session, team_id: int, flight_id: int
) -> FlightTeamLink:
    link = FlightTeamLink(flight_id=flight_id, team_id=team_id)
    session.add(link)
    session.flush()
    return link


def add_team_to_tournament(
    session: Session, team_id: int, tournament_id: int
) -> TournamentTeamLink:
    link = TournamentTeamLink(tournament_id=tournament_id, team_id=team_id)
    session.add(link)
    session.flush()
    return link


def remove_team_from_flights(session: Session, team_id: int) -> list[FlightTeamLink]:
    links = session.exec(
        select(FlightTeamLink).where(FlightTeamLink.team_id == team_id)
    ).all()
    for link in links:
        session.delete(link)
    session.flush()
    return list(links)


def remove_team_from_tournaments(
    session: Session, team_id: int
) -> list[TournamentTeamLink]:
    links = session.exec(
        select(TournamentTeamLink).where(TournamentTeamLink.team_id == team_id)
    ).all()
    for link in links:
        session.delete(link)
    session.flush()
    return list(links)


def get_golfer_link(
    session: Session, team_id: int, golfer_id: int
) -> TeamGolferLink | None:
    return session.exec(
        select(TeamGolferLink)
        .where(TeamGolferLink.team_id == team_id)
        .where(TeamGolferLink.golfer_id == golfer_id)
    ).one_or_none()


def add_golfer_link(
    session: Session, team_id: int, golfer_id: int, division_id: int, role: TeamRole
) -> TeamGolferLink:
    link = TeamGolferLink(
        team_id=team_id, golfer_id=golfer_id, division_id=division_id, role=role
    )
    session.add(link)
    session.flush()
    return link


def update_golfer_link(
    session: Session, link: TeamGolferLink, division_id: int, role: TeamRole
) -> TeamGolferLink:
    link.division_id = division_id
    link.role = role
    session.add(link)
    session.flush()
    return link


def delete_golfer_link(session: Session, link: TeamGolferLink) -> None:
    session.delete(link)
    session.flush()
