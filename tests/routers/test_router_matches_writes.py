"""Match listing, update/delete edge cases and posting match rounds."""

import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.api import app
from app.dependencies import get_current_user
from app.models.flight import Flight
from app.models.hole import Hole
from app.models.hole_result import HoleResult
from app.models.match import Match
from app.models.match_round_link import MatchRoundLink
from app.models.user import User
from tests.league_fixture import League, set_playing_handicap


@pytest.fixture()
def client_flight_editor(client_admin: TestClient):
    """A client whose user may edit flights but is not an admin."""
    app.dependency_overrides[get_current_user] = lambda: User(
        username="editor", is_admin=False, disabled=False, edit_flights=True
    )
    return client_admin


@pytest.fixture()
def open_match(league: League, session: Session) -> Match:
    """A scheduled match in the league flight with no rounds yet."""
    match = Match(
        flight_id=league.flight_id,
        week=4,
        home_team_id=league.home_team_id,
        away_team_id=league.away_team_id,
    )
    session.add(match)
    session.commit()
    return match


# --- Listing -------------------------------------------------------------------


def test_read_matches(league: League, open_match: Match, client_unauthorized):
    response = client_unauthorized.get("/matches/")
    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert data["num_matches"] == 2
    assert [m["week"] for m in data["matches"]] == [3, 4]


def test_read_matches_paginated(league: League, open_match: Match, client_unauthorized):
    data = client_unauthorized.get("/matches/", params={"offset": 1, "limit": 1}).json()
    assert data["num_matches"] == 1
    assert [m["match_id"] for m in data["matches"]] == [open_match.id]


def test_read_matches_for_away_team(league: League, client_unauthorized):
    data = client_unauthorized.get(
        "/matches/", params={"team_id": league.away_team_id}
    ).json()
    assert [m["match_id"] for m in data["matches"]] == [league.match_id]


def test_read_matches_for_home_team(league: League, client_unauthorized):
    data = client_unauthorized.get(
        "/matches/", params={"team_id": league.home_team_id}
    ).json()
    assert [m["match_id"] for m in data["matches"]] == [league.match_id]


def test_read_match_not_found(client_unauthorized: TestClient):
    response = client_unauthorized.get("/matches/99999")
    assert response.status_code == status.HTTP_404_NOT_FOUND


# --- Create, update and delete -------------------------------------------------


def test_create_match_is_committed(league: League, session: Session, client_admin):
    response = client_admin.post(
        "/matches/",
        json={
            "flight_id": league.flight_id,
            "week": 5,
            "home_team_id": league.away_team_id,
            "away_team_id": league.home_team_id,
        },
    )
    assert response.status_code == status.HTTP_201_CREATED
    session.rollback()  # committed changes survive a rollback
    assert session.get(Match, response.json()["id"]) is not None


def test_update_match_is_committed(open_match: Match, session: Session, client_admin):
    response = client_admin.patch(f"/matches/{open_match.id}", json={"home_score": 6})
    assert response.status_code == status.HTTP_200_OK
    session.rollback()
    session.expire_all()
    assert session.get(Match, open_match.id).home_score == 6


def test_update_match_not_found(client_admin: TestClient):
    response = client_admin.patch("/matches/99999", json={"home_score": 6})
    assert response.status_code == status.HTTP_404_NOT_FOUND


def test_delete_match_is_committed(open_match: Match, session: Session, client_admin):
    match_id = open_match.id
    response = client_admin.delete(f"/matches/{match_id}")
    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert response.content == b""
    session.rollback()
    assert session.get(Match, match_id) is None


def test_delete_match_not_found(client_admin: TestClient):
    response = client_admin.delete("/matches/99999")
    assert response.status_code == status.HTTP_404_NOT_FOUND


# --- Posting match rounds ------------------------------------------------------


@pytest.fixture(autouse=True)
def golfers_play_to_4(league: League, session: Session) -> None:
    """Both golfers' indexes give the playing handicap 4 the tests post, now
    that the server computes it (#433)."""
    for golfer_id in (league.home_golfer_id, league.away_golfer_id):
        set_playing_handicap(session, league.mens_tee_id, golfer_id, 4)


def match_rounds_payload(
    session: Session, league: League, match: Match, **round_overrides
) -> dict:
    holes = session.exec(select(Hole).where(Hole.tee_id == league.mens_tee_id)).all()

    def round_input(team_id: int, golfer_id: int) -> dict:
        data = {
            "team_id": team_id,
            "golfer_ids": [golfer_id],
            "golfer_playing_handicap": 4,
            "course_id": league.course_id,
            "track_id": league.track_id,
            "tee_id": league.mens_tee_id,
            "holes": [{"hole_id": h.id, "gross_score": 4} for h in holes],
        }
        data.update(round_overrides)
        return data

    return {
        "match_id": match.id,
        "flight_id": league.flight_id,
        "week": match.week,
        "date_played": "2024-06-20T00:00:00Z",
        "home_score": 7.0,
        "away_score": 4.0,
        "rounds": [
            round_input(league.home_team_id, league.home_golfer_id),
            round_input(league.away_team_id, league.away_golfer_id),
        ],
    }


def post_rounds(client: TestClient, payload: dict):
    return client.post("/matches/rounds", json=payload)


def test_post_match_rounds(league, open_match, session, client_flight_editor):
    response = post_rounds(
        client_flight_editor, match_rounds_payload(session, league, open_match)
    )
    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    # The server computes the points: every hole tied (0.5 each), and the
    # total net tied (1 each). The 7.0 - 4.0 an old client still sends is
    # ignored: the fields were removed (#438)
    assert (data["home_score"], data["away_score"]) == (2.5, 2.5)
    assert {r["golfer_id"] for r in data["rounds"]} == {
        league.home_golfer_id,
        league.away_golfer_id,
    }

    session.rollback()  # committed changes survive a rollback
    session.expire_all()
    assert session.get(Match, open_match.id).home_score == 2.5
    links = session.exec(
        select(MatchRoundLink).where(MatchRoundLink.match_id == open_match.id)
    ).all()
    assert len(links) == 2


def test_post_match_rounds_requires_golfer_ids(
    league, open_match, session, client_admin
):
    # The deprecated single golfer_id was removed (#438): it's ignored, so a
    # round without golfer_ids is malformed
    payload = match_rounds_payload(session, league, open_match)
    for round_input in payload["rounds"]:
        round_input["golfer_id"] = round_input.pop("golfer_ids")[0]

    response = post_rounds(client_admin, payload)
    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
    assert {tuple(e["loc"][-1:]) for e in response.json()["detail"]} == {
        ("golfer_ids",)
    }


def test_post_match_rounds_saves_nothing_on_missing_hole(
    league, open_match, session, client_admin
):
    payload = match_rounds_payload(session, league, open_match)
    payload["rounds"][1]["holes"].append({"hole_id": 99999, "gross_score": 4})

    response = post_rounds(client_admin, payload)
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json()["detail"] == "Hole (id=99999) not found"

    # The first round was written before the error, but nothing was committed
    session.rollback()
    session.expire_all()
    assert (
        session.exec(
            select(MatchRoundLink).where(MatchRoundLink.match_id == open_match.id)
        ).all()
        == []
    )
    assert session.get(Match, open_match.id).home_score is None


def test_post_match_rounds_requires_permission(
    league, open_match, session, client_non_admin
):
    response = post_rounds(
        client_non_admin, match_rounds_payload(session, league, open_match)
    )
    assert response.status_code == status.HTTP_403_FORBIDDEN


def test_post_match_rounds_match_not_found(league, open_match, session, client_admin):
    payload = match_rounds_payload(session, league, open_match)
    payload["match_id"] = 99999
    response = post_rounds(client_admin, payload)
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json()["detail"] == "Match (id=99999) not found"


def test_post_match_rounds_wrong_week(league, open_match, session, client_admin):
    payload = match_rounds_payload(session, league, open_match)
    payload["week"] = 9
    response = post_rounds(client_admin, payload)
    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json()["detail"] == (
        "Match input (week=9) does not match database (week=4)"
    )


def test_post_match_rounds_flight_not_found(league, open_match, session, client_admin):
    payload = match_rounds_payload(session, league, open_match)
    payload["flight_id"] = 99999
    response = post_rounds(client_admin, payload)
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json()["detail"] == "Flight (id=99999) not found"


def test_post_match_rounds_already_submitted(league: League, session, client_admin):
    match = session.get(Match, league.match_id)
    response = post_rounds(client_admin, match_rounds_payload(session, league, match))
    assert response.status_code == status.HTTP_409_CONFLICT
    assert response.json()["detail"] == (
        f"Rounds already submitted for match (id={league.match_id})"
    )


@pytest.mark.parametrize(
    "override, detail",
    [
        ({"golfer_ids": [99999]}, "Golfer (id=99999) not found"),
        ({"tee_id": 99999}, "Tee (id=99999) not found"),
    ],
)
def test_post_match_rounds_missing_records(
    league, open_match, session, client_admin, override, detail
):
    response = post_rounds(
        client_admin, match_rounds_payload(session, league, open_match, **override)
    )
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json()["detail"] == detail


def test_post_match_rounds_team_not_found(league, open_match, session, client_admin):
    response = post_rounds(
        client_admin, match_rounds_payload(session, league, open_match, team_id=99999)
    )
    assert response.status_code == status.HTTP_404_NOT_FOUND


# --- Pinned before moving match logic into a service (#302) ---------------------


@pytest.mark.parametrize("method", ["get", "patch", "delete"])
def test_match_not_found_detail(client_admin: TestClient, method: str):
    response = client_admin.request(method, "/matches/99999", json={})
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json() == {"detail": "Match not found"}


def test_post_match_rounds_scores_holes(league, open_match, session, client_admin):
    payload = match_rounds_payload(session, league, open_match)
    set_playing_handicap(session, league.mens_tee_id, league.home_golfer_id, 3)
    payload["rounds"][0]["golfer_playing_handicap"] = 3  # a stroke on holes 1-3
    # The most strokes allowed, 2 x par + 1 stroke, is over the adjusted cap
    payload["rounds"][0]["holes"] = [
        {
            "hole_id": h["hole_id"],
            "gross_score": 2 * session.get(Hole, h["hole_id"]).par + 1,
        }
        for h in payload["rounds"][0]["holes"]
    ]
    assert post_rounds(client_admin, payload).status_code == status.HTTP_200_OK

    session.rollback()
    (link,) = session.exec(
        select(MatchRoundLink).where(
            MatchRoundLink.match_id == open_match.id,
            MatchRoundLink.team_id == league.home_team_id,
        )
    ).all()
    results = session.exec(
        select(HoleResult, Hole)
        .join(Hole, Hole.id == HoleResult.hole_id)
        .where(HoleResult.round_id == link.round_id)
    ).all()
    for result, hole in results:
        assert result.gross_score == 2 * hole.par + 1
        assert result.handicap_strokes == 1
        assert result.net_score == 2 * hole.par
        # Net double bogey cap: par + 2 + strokes
        assert result.adjusted_gross_score == hole.par + 3


def lock_flight(session: Session, flight_id: int) -> None:
    flight = session.get(Flight, flight_id)
    flight.locked = True
    session.add(flight)
    session.commit()


def test_post_match_rounds_locked_flight(
    league, open_match, session, client_flight_editor
):
    lock_flight(session, league.flight_id)
    response = post_rounds(
        client_flight_editor, match_rounds_payload(session, league, open_match)
    )
    assert response.status_code == status.HTTP_409_CONFLICT
    assert response.json() == {"detail": "Flight 'Test Flight (2024)' is locked"}
    session.rollback()
    assert (
        session.exec(
            select(MatchRoundLink).where(MatchRoundLink.match_id == open_match.id)
        ).all()
        == []
    )


def test_post_match_rounds_locked_flight_as_admin(
    league, open_match, session, client_admin
):
    lock_flight(session, league.flight_id)
    response = post_rounds(
        client_admin, match_rounds_payload(session, league, open_match)
    )
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["home_score"] == 2.5


def test_post_match_rounds_team_not_in_match(
    league, open_match, session, client: TestClient
):
    payload = match_rounds_payload(
        session, league, open_match, team_id=league.tournament_team_id
    )
    response = post_rounds(client, payload)
    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json() == {
        "detail": f"Team (id={league.tournament_team_id}) is not playing in match "
        f"(id={open_match.id})"
    }


@pytest.fixture()
def client(server_error_client) -> TestClient:
    """Like client_admin, but returns server errors as 500 responses."""
    return server_error_client


def test_post_match_rounds_without_points(league, open_match, session, client_admin):
    payload = match_rounds_payload(session, league, open_match)
    del payload["home_score"], payload["away_score"]

    response = post_rounds(client_admin, payload)

    assert response.status_code == status.HTTP_200_OK
    assert (response.json()["home_score"], response.json()["away_score"]) == (
        2.5,
        2.5,
    )


def test_post_match_rounds_score_out_of_range(
    league, open_match, session, client_admin
):
    payload = match_rounds_payload(session, league, open_match)
    payload["rounds"][1]["holes"][0]["gross_score"] = 20

    response = post_rounds(client_admin, payload)

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json()["detail"].startswith("Invalid scores for Away Golfer: hole")
    session.rollback()
    assert (
        session.exec(
            select(MatchRoundLink).where(MatchRoundLink.match_id == open_match.id)
        ).all()
        == []
    )
