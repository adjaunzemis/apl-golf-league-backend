import pytest
from sqlmodel import Session, select

from app.exceptions import ConflictError, NotFoundError, ValidationError
from app.models.flight_team_link import FlightTeamLink
from app.models.golfer import Golfer, GolferAffiliation
from app.models.payment import (
    LeagueDues,
    LeagueDuesPayment,
    LeagueDuesType,
    TournamentEntryFeePayment,
)
from app.models.team import Team, TeamGolferSignupData, TeamSignupData
from app.models.team_golfer_link import TeamGolferLink, TeamRole
from app.services import teams as teams_service
from tests.league_fixture import League

# These tests cover the other sign-up rules; the window has its own tests
pytestmark = pytest.mark.usefixtures("open_signup")


@pytest.fixture()
def golfer_ids(league: League, session: Session) -> list[int]:
    """Flight dues for 2024 and two golfers without teams."""
    session.add(LeagueDues(year=2024, type=LeagueDuesType.FLIGHT_DUES, amount=40.0))
    golfers = [
        Golfer(name="New One", affiliation=GolferAffiliation.APL_EMPLOYEE),
        Golfer(name="New Two", affiliation=GolferAffiliation.APL_EMPLOYEE),
    ]
    session.add_all(golfers)
    session.commit()
    return [g.id for g in golfers]


def signup(
    league: League,
    golfers: list[tuple[int, TeamRole]],
    name: str = "New Team",
    tournament: bool = False,
) -> TeamSignupData:
    division_id = (
        league.tournament_division_id if tournament else league.flight_division_id
    )
    return TeamSignupData(
        flight_id=None if tournament else league.flight_id,
        tournament_id=league.tournament_id if tournament else None,
        name=name,
        golfer_data=[
            TeamGolferSignupData(
                golfer_id=golfer_id,
                golfer_name=f"Golfer {golfer_id}",
                role=role,
                division_id=division_id,
            )
            for golfer_id, role in golfers
        ],
    )


def dues(session: Session, golfer_id: int) -> list[LeagueDuesPayment]:
    return list(
        session.exec(
            select(LeagueDuesPayment).where(LeagueDuesPayment.golfer_id == golfer_id)
        ).all()
    )


# --- Validation ----------------------------------------------------------------


@pytest.mark.parametrize(
    "name, error, detail",
    [
        ("Ab", ValidationError, "too short"),
        ("A" * 33, ValidationError, "too long"),
        ("Bad_Name!", ValidationError, "alphanumeric characters only"),
        ("Home Team", ConflictError, "'Home Team' already exists in this flight"),
    ],
)
def test_validate_team_name(
    league: League, golfer_ids, session: Session, name, error, detail
):
    data = signup(league, [(golfer_ids[0], TeamRole.CAPTAIN)], name=name)
    with pytest.raises(error, match=detail):
        teams_service.validate_team_signup_data(session=session, team_data=data)


@pytest.mark.parametrize("name", ["Abc", "A" * 32, "O'Neil-Smith 3"])
def test_validate_team_name_limits(league: League, golfer_ids, session, name):
    data = signup(league, [(golfer_ids[0], TeamRole.CAPTAIN)], name=name)
    teams_service.validate_team_signup_data(session=session, team_data=data)


def test_validate_requires_exactly_one_event(league: League, golfer_ids, session):
    data = signup(league, [(golfer_ids[0], TeamRole.CAPTAIN)])
    for flight_id, tournament_id in [(None, None), (1, 1)]:
        data.flight_id, data.tournament_id = flight_id, tournament_id
        with pytest.raises(ValidationError, match="exactly one flight or tournament"):
            teams_service.validate_team_signup_data(session=session, team_data=data)


@pytest.mark.parametrize(
    "golfers, detail",
    [
        ([(0, TeamRole.CAPTAIN), (0, TeamRole.PLAYER)], "duplicate golfer sign-ups"),
        ([(0, TeamRole.CAPTAIN), (1, TeamRole.CAPTAIN)], "more than one captain"),
        ([(0, TeamRole.PLAYER)], "must have a captain"),
    ],
)
def test_validate_golfers(league: League, golfer_ids, session, golfers, detail):
    data = signup(league, [(golfer_ids[i], role) for i, role in golfers])
    with pytest.raises(ConflictError, match=detail):
        teams_service.validate_team_signup_data(session=session, team_data=data)


def test_validate_golfer_already_on_team(league: League, golfer_ids, session):
    data = signup(
        league,
        [(golfer_ids[0], TeamRole.CAPTAIN), (league.away_golfer_id, TeamRole.PLAYER)],
    )
    with pytest.raises(ConflictError, match="is already on a team"):
        teams_service.validate_team_signup_data(session=session, team_data=data)
    # ...unless it's the golfer's own team
    teams_service.validate_team_signup_data(
        session=session, team_data=data, exclude_team_id=league.away_team_id
    )


# --- Writes --------------------------------------------------------------------


def test_create_flight_team_commits_with_dues(league: League, golfer_ids, session):
    one, two = golfer_ids
    team = teams_service.create_team(
        session,
        signup(league, [(one, TeamRole.CAPTAIN), (two, TeamRole.SUBSTITUTE)]),
    )
    session.rollback()
    link = session.exec(
        select(FlightTeamLink).where(FlightTeamLink.team_id == team.id)
    ).one()
    assert link.flight_id == league.flight_id
    # Substitutes don't owe flight dues
    assert [d.amount_due for d in dues(session, one)] == [40.0]
    assert dues(session, two) == []


def test_create_tournament_team_entry_fees(league: League, golfer_ids, session):
    one, two = golfer_ids
    session.add(
        LeagueDuesPayment(
            golfer_id=one, year=2024, type=LeagueDuesType.FLIGHT_DUES, amount_due=40.0
        )
    )
    session.commit()
    teams_service.create_team(
        session,
        signup(
            league,
            [(one, TeamRole.CAPTAIN), (two, TeamRole.PLAYER)],
            tournament=True,
        ),
    )
    session.rollback()
    fees = {
        f.golfer_id: f.amount_due
        for f in session.exec(select(TournamentEntryFeePayment)).all()
    }
    assert fees == {one: 50.0, two: 60.0}  # member and non-member fees


def test_update_team(league: League, golfer_ids, session):
    one, two = golfer_ids
    team = teams_service.create_team(session, signup(league, [(one, TeamRole.CAPTAIN)]))
    teams_service.update_team(
        session,
        team.id,
        signup(league, [(two, TeamRole.CAPTAIN)], name="Renamed"),
    )
    session.rollback()
    session.expire_all()
    assert session.get(Team, team.id).name == "Renamed"
    links = session.exec(
        select(TeamGolferLink).where(TeamGolferLink.team_id == team.id)
    ).all()
    assert [(link.golfer_id, link.role) for link in links] == [(two, TeamRole.CAPTAIN)]
    assert dues(session, one) == []  # unpaid dues of the golfer who left


def test_delete_team(league: League, golfer_ids, session):
    team = teams_service.create_team(
        session, signup(league, [(golfer_ids[0], TeamRole.CAPTAIN)])
    )
    deleted = teams_service.delete_team(session, team.id)
    assert deleted.name == "New Team"
    session.rollback()
    assert session.get(Team, team.id) is None
    assert dues(session, golfer_ids[0]) == []


def test_unknown_team(league: League, golfer_ids, session):
    data = signup(league, [(golfer_ids[0], TeamRole.CAPTAIN)])
    for call in (
        lambda: teams_service.get_flight_team(session, 99999),
        lambda: teams_service.update_team(session, 99999, data),
        lambda: teams_service.delete_team(session, 99999),
    ):
        with pytest.raises(NotFoundError, match="Team not found"):
            call()


def test_get_flight_team(league: League, session: Session):
    team = teams_service.get_flight_team(session, league.home_team_id)
    assert (team.name, team.year, team.flight_id) == (
        "Home Team",
        2024,
        league.flight_id,
    )
    assert [g.golfer_id for g in team.golfers] == [league.home_golfer_id]


def test_get_flight_team_without_golfers(league: League, session: Session):
    team_db = Team(name="Empty Team")
    session.add(team_db)
    session.flush()
    session.add(FlightTeamLink(flight_id=league.flight_id, team_id=team_db.id))
    session.flush()

    team = teams_service.get_flight_team(session, team_db.id)
    assert (team.name, team.year, team.flight_id) == (
        "Empty Team",
        2024,
        league.flight_id,
    )
    assert team.golfers == []
    assert team.matches == []


def test_get_flight_team_not_on_flight(league: League, session: Session):
    with pytest.raises(ValidationError, match="'Tee Party' is not on a flight"):
        teams_service.get_flight_team(session, league.tournament_team_id)
