"""Pre-existing bugs found while adding response models (#328).

Each test is a strict xfail; the fix removes the marker.
"""

import pytest
from fastapi import status
from fastapi.testclient import TestClient

from app.api import app
from app.models.tournament import TournamentInfo
from tests.league_fixture import League


@pytest.fixture()
def client(client_admin) -> TestClient:
    """Like client_admin, but returns server errors as 500 responses."""
    return TestClient(app, raise_server_exceptions=False)


@pytest.mark.parametrize("part", ["info", "standings"])
def test_tournament_at_course_without_address(
    league: League, client: TestClient, part: str
):
    # The league fixture's course has no address or phone
    response = client.get(f"/tournaments/{part}/{league.tournament_id}")
    assert response.status_code == status.HTTP_200_OK


@pytest.mark.parametrize(
    "url",
    [
        "/flights/info/99999",
        "/flights/matches/99999",
        "/flights/standings/99999",
        "/flights/statistics/99999",
        "/tournaments/info/99999",
        "/tournaments/standings/99999",
        "/tournaments/handicaps/99999",
        "/tournaments/team-rounds/99999",
    ],
)
def test_unknown_id_returns_404(client: TestClient, url: str):
    assert client.get(url).status_code == status.HTTP_404_NOT_FOUND


def test_tournament_info_allows_empty_optional_fields():
    # Every optional column can be empty in the database (#349)
    info = TournamentInfo(
        id=1,
        year=2024,
        name="Tournament",
        date=None,
        course=None,
        address=None,
        phone=None,
        logo_url=None,
        secretary="Secretary",
        secretary_email=None,
        signup_start_date=None,
        signup_stop_date=None,
        members_entry_fee=None,
        non_members_entry_fee=None,
        num_teams=0,
    )
    assert info.address is None


def test_team_rounds_for_flight_team_returns_404(league: League, client: TestClient):
    # A team that exists but isn't in a tournament (#350)
    response = client.get(f"/tournaments/team-rounds/{league.home_team_id}")
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json()["detail"] == "Tournament team not found"


@pytest.mark.parametrize(
    "url",
    [
        "/flights/info/{flight_id}",
        "/flights/matches/{flight_id}",
        "/flights/standings/{flight_id}",
        "/flights/statistics/{flight_id}",
        "/tournaments/handicaps/{tournament_id}",
        "/tournaments/team-rounds/{tournament_team_id}",
    ],
)
def test_known_ids_still_return_200(league: League, client: TestClient, url: str):
    ids = {
        "flight_id": league.flight_id,
        "tournament_id": league.tournament_id,
        "tournament_team_id": league.tournament_team_id,
    }
    assert client.get(url.format(**ids)).status_code == status.HTTP_200_OK
