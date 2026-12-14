"""Tournament team scorecards and previews (#436)."""

from fastapi import status
from fastapi.testclient import TestClient
from sqlmodel import Session

from tests.league_fixture import League
from tests.routers.test_router_tournaments_writes import rounds_payload


def test_read_team_scorecard(league: League, client_unauthorized: TestClient):
    response = client_unauthorized.get(
        f"/tournaments/{league.tournament_id}/teams/{league.tournament_team_id}/scorecard"
    )
    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert data["team_id"] == league.tournament_team_id
    assert [r["tee_id"] for r in data["rounds"]] == [
        league.ladies_tee_id,
        league.mens_tee_id,
    ]
    assert len(data["rounds"][0]["holes"]) == 3


def test_read_team_scorecard_not_found(league: League, client_unauthorized: TestClient):
    response = client_unauthorized.get(
        f"/tournaments/{league.tournament_id}/teams/{league.home_team_id}/scorecard"
    )
    assert response.status_code == status.HTTP_404_NOT_FOUND


def test_preview_tournament_rounds(
    league: League, session: Session, client_unauthorized: TestClient
):
    payload = rounds_payload(session, league)
    del payload["rounds"][0]["golfer_playing_handicap"]

    response = client_unauthorized.post(
        f"/tournaments/{league.tournament_id}/rounds/preview", json=payload
    )

    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert data["is_valid"] is True
    assert data["rounds"][0]["playing_handicap"] == 0
    (team,) = data["team_rounds"]
    assert team["gross_score"] == 12


def test_preview_tournament_rounds_other_tournament(
    league: League, session: Session, client_unauthorized: TestClient
):
    response = client_unauthorized.post(
        "/tournaments/99999/rounds/preview", json=rounds_payload(session, league)
    )
    assert response.status_code == status.HTTP_400_BAD_REQUEST
