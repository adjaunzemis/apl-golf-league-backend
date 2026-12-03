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


@pytest.mark.xfail(
    strict=True,
    reason="Unknown ids raise inside the repository and return 500 instead of 404 #350",
)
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
