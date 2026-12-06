"""Who may create or change teams, depending on the sign-up window (#378)."""

import pytest
from sqlmodel import Session

from app.exceptions import ForbiddenError, NotFoundError
from app.models.flight import Flight
from app.models.team import TeamSignupData
from app.models.tournament import Tournament
from app.models.user import User
from app.services import teams as teams_service
from tests.conftest import set_signup_window
from tests.league_fixture import League

ANYONE = None
PLAYER = User(username="player", is_admin=False, disabled=False)
ADMIN = User(username="admin", is_admin=True, disabled=False)
FLIGHT_EDITOR = User(username="fe", is_admin=False, edit_flights=True, disabled=False)
TOURNAMENT_EDITOR = User(
    username="te", is_admin=False, edit_tournaments=True, disabled=False
)
EVERYONE = [ANYONE, PLAYER, ADMIN, FLIGHT_EDITOR, TOURNAMENT_EDITOR]


def check(session: Session, league: League, user: User | None, event: str) -> None:
    if event == "flight":
        teams_service.check_signup_allowed(session, user, flight_id=league.flight_id)
    else:
        teams_service.check_signup_allowed(
            session, user, tournament_id=league.tournament_id
        )


@pytest.mark.parametrize("event", ["flight", "tournament"])
@pytest.mark.parametrize("user", EVERYONE)
def test_open_signup_allows_anyone(
    league: League, session: Session, event: str, user: User | None
):
    record = session.get(
        Flight if event == "flight" else Tournament,
        league.flight_id if event == "flight" else league.tournament_id,
    )
    set_signup_window(session, record, open_now=True)
    check(session, league, user, event)


@pytest.mark.parametrize(
    "event, allowed",
    [
        ("flight", [ADMIN, FLIGHT_EDITOR]),
        ("tournament", [ADMIN, TOURNAMENT_EDITOR]),
    ],
)
def test_closed_signup_allows_admins_and_editors(
    league: League, session: Session, event: str, allowed: list[User]
):
    record = session.get(
        Flight if event == "flight" else Tournament,
        league.flight_id if event == "flight" else league.tournament_id,
    )
    set_signup_window(session, record, open_now=False)
    for user in EVERYONE:
        if user in allowed:
            check(session, league, user, event)
        else:
            with pytest.raises(
                ForbiddenError,
                match=f"Sign-up for {event} '{record.name} \\({record.year}\\)' "
                "is closed",
            ):
                check(session, league, user, event)


@pytest.mark.parametrize("start, stop", [(True, False), (False, True), (False, False)])
def test_tournament_without_dates_is_closed(
    league: League, session: Session, start: bool, stop: bool
):
    tournament = session.get(Tournament, league.tournament_id)
    set_signup_window(session, tournament, open_now=True)
    if not start:
        tournament.signup_start_date = None
    if not stop:
        tournament.signup_stop_date = None
    session.add(tournament)
    session.commit()

    with pytest.raises(ForbiddenError, match="is closed"):
        check(session, league, ANYONE, "tournament")
    check(session, league, TOURNAMENT_EDITOR, "tournament")


def test_unknown_flight_or_tournament(session: Session):
    with pytest.raises(NotFoundError, match=r"Flight \(id=99999\) not found"):
        teams_service.check_signup_allowed(session, ANYONE, flight_id=99999)
    with pytest.raises(NotFoundError, match=r"Tournament \(id=99999\) not found"):
        teams_service.check_signup_allowed(session, ANYONE, tournament_id=99999)


def test_create_team_checks_window(league: League, session: Session):
    set_signup_window(session, session.get(Flight, league.flight_id), open_now=False)
    data = TeamSignupData(flight_id=league.flight_id, name="Late Team", golfer_data=[])
    with pytest.raises(ForbiddenError, match="is closed"):
        teams_service.create_team(session, data, ANYONE)


def test_update_team_checks_the_teams_own_flight(league: League, session: Session):
    # Naming another flight whose sign-up is open doesn't get around the
    # closed window of the team's own flight
    own_flight = session.get(Flight, league.flight_id)
    other_flight = Flight(
        name="Open Flight",
        year=2024,
        secretary="Sec",
        signup_start_date=own_flight.signup_start_date,
        signup_stop_date=own_flight.signup_stop_date,
        start_date=own_flight.start_date,
        weeks=18,
    )
    session.add(other_flight)
    session.commit()
    set_signup_window(session, own_flight, open_now=False)
    set_signup_window(session, other_flight, open_now=True)

    data = TeamSignupData(flight_id=other_flight.id, name="Home Team", golfer_data=[])
    with pytest.raises(ForbiddenError, match="'Test Flight \(2024\)' is closed"):
        teams_service.update_team(session, league.home_team_id, data, ANYONE)
