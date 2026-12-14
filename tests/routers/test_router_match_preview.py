"""Match previews and blank match scorecards (#434)."""

import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.models.match import Match
from app.models.match_round_link import MatchRoundLink
from tests.league_fixture import League, set_playing_handicap
from tests.routers.test_router_matches_writes import match_rounds_payload


@pytest.fixture()
def open_match(league: League, session: Session) -> Match:
    match = Match(
        flight_id=league.flight_id,
        week=4,
        home_team_id=league.home_team_id,
        away_team_id=league.away_team_id,
    )
    session.add(match)
    session.commit()
    for golfer_id in (league.home_golfer_id, league.away_golfer_id):
        set_playing_handicap(session, league.mens_tee_id, golfer_id, 4)
    return match


def test_preview_match(
    league: League, open_match: Match, session: Session, client_unauthorized
):
    payload = match_rounds_payload(session, league, open_match)

    response = client_unauthorized.post(
        f"/matches/{open_match.id}/preview", json=payload
    )

    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert data["is_valid"] is True
    assert [r["playing_handicap"] for r in data["rounds"]] == [4, 4]
    assert [r["winner"] for r in data["hole_results"]] == ["Tie", "Tie", "Tie"]
    assert data["winner"] == "Tie"
    assert data["winner_team_id"] is None
    session.rollback()
    assert not session.exec(
        select(MatchRoundLink).where(MatchRoundLink.match_id == open_match.id)
    ).all()


def test_preview_match_with_unentered_holes(
    league: League, open_match: Match, session: Session, client_unauthorized
):
    payload = match_rounds_payload(session, league, open_match)
    payload["rounds"][1]["holes"][0]["gross_score"] = 0

    response = client_unauthorized.post(
        f"/matches/{open_match.id}/preview", json=payload
    )

    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert data["is_valid"] is False
    assert data["home_score"] is None
    assert len(data["hole_results"]) == 3


def test_preview_match_other_match(
    league: League, open_match: Match, session: Session, client_unauthorized
):
    payload = match_rounds_payload(session, league, open_match)

    response = client_unauthorized.post(
        f"/matches/{league.match_id}/preview", json=payload
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST


def test_read_match_scorecard(
    league: League, open_match: Match, client_unauthorized: TestClient
):
    response = client_unauthorized.get(
        f"/matches/{open_match.id}/scorecard",
        params={"track_id": league.track_id, "date_played": "2024-06-20T00:00:00Z"},
    )

    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    (home,) = data["home_team"]["golfers"]
    assert home["tee_id"] == league.mens_tee_id
    assert home["playing_handicap"] == 4
    assert [h["handicap_strokes"] for h in home["holes"]] == [1, 1, 1]
    (away,) = data["away_team"]["golfers"]
    assert away["golfer_id"] == league.away_golfer_id


def test_read_match_scorecard_defaults_to_today(
    league: League, open_match: Match, client_unauthorized: TestClient
):
    response = client_unauthorized.get(
        f"/matches/{open_match.id}/scorecard", params={"track_id": league.track_id}
    )
    assert response.status_code == status.HTTP_200_OK


@pytest.mark.parametrize("missing", ["match", "track"])
def test_read_match_scorecard_not_found(
    league: League, open_match: Match, client_unauthorized: TestClient, missing
):
    match_id = 99999 if missing == "match" else open_match.id
    track_id = 99999 if missing == "track" else league.track_id
    response = client_unauthorized.get(
        f"/matches/{match_id}/scorecard", params={"track_id": track_id}
    )
    assert response.status_code == status.HTTP_404_NOT_FOUND


def test_read_match_scorecard_requires_track(
    open_match: Match, client_unauthorized: TestClient
):
    response = client_unauthorized.get(f"/matches/{open_match.id}/scorecard")
    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


def test_preview_rounds_without_match(
    league: League, open_match: Match, session: Session, client_unauthorized
):
    payload = match_rounds_payload(session, league, open_match)
    for round_payload in payload["rounds"]:
        del round_payload["golfer_playing_handicap"]
        for hole in round_payload["holes"]:
            hole["gross_score"] = 0
    body = {
        "home_team_id": league.home_team_id,
        "away_team_id": league.away_team_id,
        "date_played": payload["date_played"],
        "rounds": payload["rounds"],
    }

    response = client_unauthorized.post("/matches/preview", json=body)

    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert data["match_id"] is None
    assert [r["playing_handicap"] for r in data["rounds"]] == [4, 4]
    assert [h["handicap_strokes"] for h in data["rounds"][0]["holes"]] == [1, 1, 1]
    assert data["is_valid"] is False
