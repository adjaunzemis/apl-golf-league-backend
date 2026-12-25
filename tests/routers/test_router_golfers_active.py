"""Whether each golfer is active in a season, in the golfer list (#485)."""

from datetime import datetime, timezone

import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.models.golfer import Golfer, GolferAffiliation
from app.models.match_round_link import MatchRoundLink
from app.models.payment import LeagueDuesPayment, LeagueDuesType
from app.models.round import Round, RoundType, ScoringType
from app.models.round_golfer_link import RoundGolferLink
from app.models.season import Season
from app.models.team_golfer_link import TeamGolferLink, TeamRole
from tests.league_fixture import League


@pytest.fixture()
def golfers(league: League, session: Session) -> dict[str, int]:
    """The league's 2024 golfers, plus one for each rule and its near misses."""
    names = [
        "Played as a sub",
        "Listed as a sub",
        "Paid dues",
        "Dues waived",
        "Dues unpaid",
        "Paid for 2025",
        "Nobody",
    ]
    added = {
        name: Golfer(name=name, affiliation=GolferAffiliation.APL_EMPLOYEE)
        for name in names
    }
    session.add_all(added.values())
    session.flush()
    ids = {name: golfer.id for name, golfer in added.items()}

    # Substitutes: both get a substitute link; only one plays a match round
    for name in ("Played as a sub", "Listed as a sub"):
        session.add(
            TeamGolferLink(
                team_id=league.home_team_id,
                golfer_id=ids[name],
                division_id=league.flight_division_id,
                role=TeamRole.SUBSTITUTE,
            )
        )
    sub_round = Round(
        tee_id=league.mens_tee_id,
        type=RoundType.FLIGHT,
        scoring_type=ScoringType.INDIVIDUAL,
        date_played=datetime(2024, 6, 8, tzinfo=timezone.utc),
        date_updated=datetime(2024, 6, 8, tzinfo=timezone.utc),
    )
    session.add(sub_round)
    session.flush()
    session.add_all(
        [
            RoundGolferLink(
                round_id=sub_round.id,
                golfer_id=ids["Played as a sub"],
                playing_handicap=5,
            ),
            MatchRoundLink(
                match_id=league.match_id,
                round_id=sub_round.id,
                team_id=league.home_team_id,
            ),
        ]
    )

    def dues(name: str, *, year=2024, due=30.0, paid=True, kind=None):
        session.add(
            LeagueDuesPayment(
                golfer_id=ids[name],
                year=year,
                type=kind or LeagueDuesType.FLIGHT_DUES,
                amount_due=due,
                amount_paid=due if paid else 0,
                is_paid=paid,
            )
        )

    dues("Paid dues", kind=LeagueDuesType.TOURNAMENT_ONLY_DUES)
    dues("Dues waived", due=0)
    dues("Dues unpaid", paid=False)
    dues("Paid for 2025", year=2025)
    session.add_all([Season(year=2024, is_active=True), Season(year=2025)])
    session.commit()
    return {
        **ids,
        "Home Golfer": league.home_golfer_id,
        "Away Golfer": league.away_golfer_id,
        "Tournament Golfer": league.tournament_golfer_id,
    }


def active(client: TestClient, query: str = "") -> dict[str, bool]:
    response = client.get(f"/golfers/info{query}")
    assert response.status_code == status.HTTP_200_OK
    return {golfer["name"]: golfer["active"] for golfer in response.json()}


def test_each_rule_makes_a_golfer_active(golfers, client_unauthorized: TestClient):
    assert active(client_unauthorized, "?year=2024") == {
        # On a roster: a flight team, and a tournament team
        "Home Golfer": True,
        "Away Golfer": True,
        "Tournament Golfer": True,
        # Played a match round as a substitute; being on the list isn't enough
        "Played as a sub": True,
        "Listed as a sub": False,
        # Dues paid, of either type, or waived; not unpaid, nor another year's
        "Paid dues": True,
        "Dues waived": True,
        "Dues unpaid": False,
        "Paid for 2025": False,
        "Nobody": False,
    }


def test_active_one_year_but_not_the_next(golfers, client_unauthorized: TestClient):
    status_2025 = active(client_unauthorized, "?year=2025")
    assert status_2025["Paid for 2025"] is True
    assert {name for name, is_active in status_2025.items() if is_active} == {
        "Paid for 2025"
    }


def test_the_active_season_by_default(
    golfers, session: Session, client_unauthorized: TestClient
):
    assert active(client_unauthorized)["Home Golfer"] is True

    session.get(Season, 2024).is_active = False
    session.get(Season, 2025).is_active = True
    session.commit()
    assert active(client_unauthorized)["Home Golfer"] is False
    assert active(client_unauthorized)["Paid for 2025"] is True


def test_one_request_lists_every_golfer(golfers, client_unauthorized: TestClient):
    listed = client_unauthorized.get("/golfers/info").json()
    assert {golfer["id"] for golfer in listed} == set(golfers.values())


def test_a_year_before_the_league_is_refused(client_unauthorized: TestClient):
    response = client_unauthorized.get("/golfers/info?year=1999")
    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
