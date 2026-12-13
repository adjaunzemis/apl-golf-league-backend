"""Hole results and winners in match responses (#435)."""

from fastapi import status
from fastapi.testclient import TestClient

from tests.league_fixture import League


def check_results(match: dict, league: League) -> None:
    assert [r["winner"] for r in match["hole_results"]] == ["Tie", "Away", "Away"]
    assert match["winner"] == "Home"
    assert match["winner_team_id"] == league.home_team_id


def test_read_match(league: League, client_unauthorized: TestClient):
    response = client_unauthorized.get(f"/matches/{league.match_id}")
    assert response.status_code == status.HTTP_200_OK
    check_results(response.json(), league)


def test_read_matches(league: League, client_unauthorized: TestClient):
    response = client_unauthorized.get(
        "/matches/", params={"team_id": league.home_team_id}
    )
    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert data["num_matches"] == 1
    check_results(data["matches"][0], league)


def test_read_team_matches(league: League, client_unauthorized: TestClient):
    response = client_unauthorized.get(f"/teams/{league.home_team_id}")
    assert response.status_code == status.HTTP_200_OK
    (match,) = response.json()["matches"]
    check_results(match, league)
