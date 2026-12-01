import pytest
from sqlalchemy.exc import MultipleResultsFound
from sqlmodel import Session, select

from app.database import payments as db_payments
from app.database import teams as db_teams
from app.models.payment import (
    LeagueDuesPayment,
    LeagueDuesType,
    TournamentEntryFeePayment,
    TournamentEntryFeeType,
)
from app.models.team import Team
from app.models.team_golfer_link import TeamGolferLink, TeamRole
from app.models.tournament_team_link import TournamentTeamLink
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


def test_get_teams_and_team_events(session: Session, league: League):
    assert [t.id for t in db_teams.get_teams(session, offset=1, limit=1)] == [
        league.away_team_id
    ]
    assert db_teams.get_flight_id_for_team(session, league.home_team_id) == (
        league.flight_id
    )
    assert db_teams.get_flight_id_for_team(session, league.tournament_team_id) is None
    assert db_teams.get_tournament_id_for_team(session, league.tournament_team_id) == (
        league.tournament_id
    )
    assert db_teams.get_tournament_id_for_team(session, league.home_team_id) is None


def test_find_teams_by_name(session: Session, league: League):
    found = db_teams.find_flight_team_by_name(session, league.flight_id, "Home Team")
    assert found.id == league.home_team_id
    assert (
        db_teams.find_flight_team_by_name(
            session, league.flight_id, "Home Team", exclude_team_id=league.home_team_id
        )
        is None
    )
    found = db_teams.find_tournament_team_by_name(
        session, league.tournament_id, "Tee Party"
    )
    assert found.id == league.tournament_team_id
    assert (
        db_teams.find_tournament_team_by_name(
            session,
            league.tournament_id,
            "Tee Party",
            exclude_team_id=league.tournament_team_id,
        )
        is None
    )


def test_get_golfer_ids_in_events(session: Session, league: League):
    assert set(db_teams.get_golfer_ids_in_flight(session, league.flight_id)) == {
        league.home_golfer_id,
        league.away_golfer_id,
    }
    assert db_teams.get_golfer_ids_in_flight(
        session, league.flight_id, exclude_team_id=league.home_team_id
    ) == [league.away_golfer_id]
    assert db_teams.get_golfer_ids_in_tournament(session, league.tournament_id) == [
        league.tournament_golfer_id
    ]
    assert (
        db_teams.get_golfer_ids_in_tournament(
            session, league.tournament_id, exclude_team_id=league.tournament_team_id
        )
        == []
    )


def test_get_golfer_ids_in_flight_excludes_substitutes(
    session: Session, league: League
):
    (link,) = db_teams.get_golfer_links(session, league.away_team_id)
    db_teams.update_golfer_link(
        session, link, division_id=link.division_id, role=TeamRole.SUBSTITUTE
    )
    assert db_teams.get_golfer_ids_in_flight(session, league.flight_id) == [
        league.home_golfer_id
    ]


def test_get_golfer_flight_team_links_in_year(session: Session, league: League):
    assert (
        db_teams.get_golfer_flight_team_links_in_year(
            session,
            golfer_id=league.home_golfer_id,
            year=2024,
            exclude_team_id=league.away_team_id,
        )[0].team_id
        == league.home_team_id
    )
    assert (
        db_teams.get_golfer_flight_team_links_in_year(
            session,
            golfer_id=league.home_golfer_id,
            year=2024,
            exclude_team_id=league.home_team_id,
        )
        == []
    )


def test_team_lifecycle(session: Session, league: League):
    team = db_teams.create_team(session, "Fresh")
    db_teams.add_team_to_flight(session, team_id=team.id, flight_id=league.flight_id)
    db_teams.add_team_to_tournament(
        session, team_id=team.id, tournament_id=league.tournament_id
    )
    link = db_teams.add_golfer_link(
        session,
        team_id=team.id,
        golfer_id=league.tournament_golfer_id,
        division_id=league.flight_division_id,
        role=TeamRole.PLAYER,
    )
    assert db_teams.get_golfer_link(session, team.id, league.tournament_golfer_id)

    db_teams.update_golfer_link(
        session, link, division_id=league.tournament_division_id, role=TeamRole.CAPTAIN
    )
    assert db_teams.get_golfer_link(
        session, team.id, league.tournament_golfer_id
    ).role == (TeamRole.CAPTAIN)

    assert db_teams.rename_team(session, team, "Renamed").name == "Renamed"

    db_teams.delete_golfer_link(session, link)
    assert (
        db_teams.get_golfer_link(session, team.id, league.tournament_golfer_id) is None
    )
    assert [
        lnk.flight_id for lnk in db_teams.remove_team_from_flights(session, team.id)
    ] == [league.flight_id]
    assert [
        lnk.tournament_id
        for lnk in db_teams.remove_team_from_tournaments(session, team.id)
    ] == [league.tournament_id]
    db_teams.delete_team(session, team)
    assert db_teams.get_by_id(session, team.id) is None

    # Nothing is committed
    session.rollback()
    assert session.exec(select(Team).where(Team.name == "Fresh")).all() == []


def test_delete_team_after_removing_golfer_links(session: Session, league: League):
    # The team's golfers are loaded before its links are removed; deleting the
    # team must not try to delete those links again.
    # Uses the tournament team: flight teams have matches, which block deleting
    # a team until #326 adds cascades.
    team = db_teams.get_by_id(session, league.tournament_team_id)
    assert [g.id for g in team.golfers] == [league.tournament_golfer_id]
    for link in db_teams.get_golfer_links(session, team.id):
        db_teams.delete_golfer_link(session, link)
    db_teams.remove_team_from_tournaments(session, team.id)
    db_teams.delete_team(session, team)
    session.commit()
    assert session.get(Team, league.tournament_team_id) is None
    assert (
        session.exec(
            select(TournamentTeamLink).where(
                TournamentTeamLink.team_id == league.tournament_team_id
            )
        ).all()
        == []
    )


def test_dues_and_fee_payment_lookups(session: Session, league: League):
    golfer_id = league.home_golfer_id
    session.add_all(
        [
            LeagueDuesPayment(
                golfer_id=golfer_id,
                year=2024,
                type=LeagueDuesType.FLIGHT_DUES,
                amount_due=40.0,
            ),
            TournamentEntryFeePayment(
                golfer_id=golfer_id,
                year=2024,
                tournament_id=league.tournament_id,
                type=TournamentEntryFeeType.MEMBER_FEE,
                amount_due=50.0,
            ),
        ]
    )
    session.commit()

    dues = db_payments.find_league_dues_payment(session, golfer_id, 2024)
    assert dues.amount_due == 40.0
    assert (
        db_payments.find_league_dues_payment(
            session, golfer_id, 2024, LeagueDuesType.FLIGHT_DUES
        )
        == dues
    )
    assert (
        db_payments.find_league_dues_payment(
            session, golfer_id, 2024, LeagueDuesType.TOURNAMENT_ONLY_DUES
        )
        is None
    )
    fee = db_payments.find_tournament_entry_fee_payment(
        session, league.tournament_id, golfer_id
    )
    assert fee.amount_due == 50.0

    db_payments.delete_league_dues_payment(session, dues)
    db_payments.delete_tournament_entry_fee_payment(session, fee)
    assert db_payments.find_league_dues_payment(session, golfer_id, 2024) is None
    assert (
        db_payments.find_tournament_entry_fee_payment(
            session, league.tournament_id, golfer_id
        )
        is None
    )


def test_find_league_dues_payment_without_type_is_ambiguous(
    session: Session, league: League
):
    for dues_type in LeagueDuesType:
        session.add(
            LeagueDuesPayment(
                golfer_id=league.home_golfer_id,
                year=2024,
                type=dues_type,
                amount_due=10.0,
            )
        )
    session.commit()
    with pytest.raises(MultipleResultsFound):
        db_payments.find_league_dues_payment(session, league.home_golfer_id, 2024)
