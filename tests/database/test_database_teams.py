from sqlmodel import Session, select

from app.database import teams as db_teams
from app.models.team_golfer_link import TeamGolferLink, TeamRole
from tests.league_fixture import League


def test_get_golfer_links(session: Session, league: League):
    links = db_teams.get_golfer_links(session, league.home_team_id)
    assert [(link.golfer_id, link.role) for link in links] == [
        (league.home_golfer_id, TeamRole.CAPTAIN)
    ]
    assert db_teams.get_golfer_links(session, 99999) == []


def test_replace_golfer_link_division(session: Session, league: League):
    (link,) = db_teams.get_golfer_links(session, league.home_team_id)
    new_link = db_teams.replace_golfer_link_division(
        session, link, league.tournament_division_id
    )
    assert new_link.division_id == league.tournament_division_id
    assert new_link.role == TeamRole.CAPTAIN

    session.commit()
    session.expire_all()
    links = session.exec(
        select(TeamGolferLink).where(TeamGolferLink.team_id == league.home_team_id)
    ).all()
    assert [(link.golfer_id, link.division_id, link.role) for link in links] == [
        (league.home_golfer_id, league.tournament_division_id, TeamRole.CAPTAIN)
    ]
