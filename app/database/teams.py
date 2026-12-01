from sqlmodel import Session, or_, select

from app.models.division import Division
from app.models.golfer import Golfer, GolferTeamData
from app.models.match import Match
from app.models.team import Team
from app.models.team_golfer_link import TeamGolferLink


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
