"""Round and hole-result CRUD, listing filters, and round-golfer updates."""

from datetime import datetime, timezone

import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.models.hole_result import HoleResult
from app.models.match import Match
from app.models.match_round_link import MatchRoundLink
from app.models.round import Round, RoundType, ScoringType
from app.models.round_golfer_link import RoundGolferLink
from app.models.tournament_round_link import TournamentRoundLink
from app.utilities.apl_handicap_system import APLHandicapSystem
from app.utilities.apl_legacy_handicap_system import APLLegacyHandicapSystem
from tests.league_fixture import League

# --- Listing -------------------------------------------------------------------


def round_ids(response) -> set[int]:
    assert response.status_code == status.HTTP_200_OK
    return {r["round_id"] for r in response.json()}


def test_read_rounds(league: League, client_unauthorized: TestClient):
    assert round_ids(client_unauthorized.get("/rounds/")) == {
        league.home_round_id,
        league.away_round_id,
        league.tournament_round_id,
    }


def test_read_rounds_for_golfer(league: League, client_unauthorized: TestClient):
    response = client_unauthorized.get(
        "/rounds/", params={"golfer_id": league.tournament_golfer_id}
    )
    assert round_ids(response) == {league.tournament_round_id}


def test_read_rounds_for_year(league: League, client_unauthorized: TestClient):
    assert (
        len(round_ids(client_unauthorized.get("/rounds/", params={"year": 2024}))) == 3
    )
    assert (
        round_ids(client_unauthorized.get("/rounds/", params={"year": 2023})) == set()
    )


def test_read_rounds_for_golfer_and_year(league: League, client_unauthorized):
    params = {"golfer_id": league.home_golfer_id, "year": 2024}
    assert round_ids(client_unauthorized.get("/rounds/", params=params)) == {
        league.home_round_id
    }


# --- Round CRUD ----------------------------------------------------------------


def test_create_round(league: League, session: Session, client_admin: TestClient):
    response = client_admin.post(
        "/rounds/",
        json={
            "tee_id": league.mens_tee_id,
            "type": RoundType.FLIGHT,
            "scoring_type": ScoringType.INDIVIDUAL,
            "date_played": "2024-08-01T00:00:00Z",
            "date_updated": "2024-08-01T00:00:00Z",
        },
    )
    assert response.status_code == status.HTTP_201_CREATED
    session.rollback()  # committed changes survive a rollback
    assert session.get(Round, response.json()["id"]) is not None


def test_read_round(league: League, client_unauthorized: TestClient):
    response = client_unauthorized.get(f"/rounds/{league.home_round_id}")
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["id"] == league.home_round_id


def test_read_round_not_found(client_unauthorized: TestClient):
    assert client_unauthorized.get("/rounds/99999").status_code == 404


def test_update_round(league: League, session: Session, client_admin: TestClient):
    response = client_admin.patch(
        f"/rounds/{league.home_round_id}", json={"type": RoundType.PLAYOFF}
    )
    assert response.status_code == status.HTTP_200_OK
    session.rollback()
    session.expire_all()
    assert session.get(Round, league.home_round_id).type == RoundType.PLAYOFF


def test_update_round_not_found(client_admin: TestClient):
    response = client_admin.patch("/rounds/99999", json={"type": RoundType.PLAYOFF})
    assert response.status_code == status.HTTP_404_NOT_FOUND


def test_delete_round(league: League, session: Session, client_admin: TestClient):
    bare_round = Round(
        tee_id=league.mens_tee_id,
        type=RoundType.FLIGHT,
        scoring_type=ScoringType.INDIVIDUAL,
        date_played=datetime(2024, 8, 1, tzinfo=timezone.utc),
        date_updated=datetime(2024, 8, 1, tzinfo=timezone.utc),
    )
    session.add(bare_round)
    session.commit()

    response = client_admin.delete(f"/rounds/{bare_round.id}")
    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert response.content == b""
    session.rollback()
    assert session.get(Round, bare_round.id) is None


def test_delete_round_with_hole_results(
    league: League, session: Session, client_admin: TestClient
):
    round_id = league.home_round_id  # has hole results, a golfer and a match
    response = client_admin.delete(f"/rounds/{round_id}")
    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert response.content == b""

    session.rollback()  # committed changes survive a rollback
    assert session.get(Round, round_id) is None
    for model in (HoleResult, RoundGolferLink, MatchRoundLink, TournamentRoundLink):
        assert session.exec(select(model).where(model.round_id == round_id)).all() == []
    # The match itself and the other rounds are untouched
    assert session.get(Match, league.match_id) is not None
    assert session.get(Round, league.away_round_id) is not None


def test_delete_round_not_found(client_admin: TestClient):
    assert client_admin.delete("/rounds/99999").status_code == 404


# --- Hole result CRUD ----------------------------------------------------------


def first_hole_result(session: Session, round_id: int) -> HoleResult:
    return session.exec(
        select(HoleResult).where(HoleResult.round_id == round_id)
    ).first()


def test_read_hole_results(league: League, client_unauthorized: TestClient):
    response = client_unauthorized.get("/rounds/hole_results/", params={"limit": 4})
    assert response.status_code == status.HTTP_200_OK
    assert len(response.json()) == 4


def test_create_hole_result(league: League, session: Session, client_admin):
    hole = first_hole_result(session, league.home_round_id)
    response = client_admin.post(
        "/rounds/hole_results/",
        json={
            "round_id": league.tournament_round_id,
            "hole_id": hole.hole_id,
            "handicap_strokes": 0,
            "gross_score": 4,
            "adjusted_gross_score": 4,
            "net_score": 4,
        },
    )
    assert response.status_code == status.HTTP_201_CREATED
    session.rollback()
    assert session.get(HoleResult, response.json()["id"]) is not None


def test_read_hole_result(league: League, session: Session, client_unauthorized):
    hole_result = first_hole_result(session, league.home_round_id)
    response = client_unauthorized.get(f"/rounds/hole_results/{hole_result.id}")
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["hole"]["id"] == hole_result.hole_id


def test_read_hole_result_not_found(client_unauthorized: TestClient):
    assert client_unauthorized.get("/rounds/hole_results/99999").status_code == 404


def test_update_hole_result(league: League, session: Session, client_admin):
    hole_result = first_hole_result(session, league.home_round_id)
    response = client_admin.patch(
        f"/rounds/hole_results/{hole_result.id}", json={"gross_score": 9}
    )
    assert response.status_code == status.HTTP_200_OK
    session.rollback()
    session.expire_all()
    assert session.get(HoleResult, hole_result.id).gross_score == 9


def test_update_hole_result_not_found(client_admin: TestClient):
    response = client_admin.patch("/rounds/hole_results/99999", json={"net_score": 1})
    assert response.status_code == status.HTTP_404_NOT_FOUND


def test_delete_hole_result(league: League, session: Session, client_admin):
    hole_result_id = first_hole_result(session, league.home_round_id).id
    response = client_admin.delete(f"/rounds/hole_results/{hole_result_id}")
    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert response.content == b""
    session.rollback()
    assert session.get(HoleResult, hole_result_id) is None


def test_delete_hole_result_not_found(client_admin: TestClient):
    assert client_admin.delete("/rounds/hole_results/99999").status_code == 404


# --- Reassigning a round to another golfer -------------------------------------


def reassign(client: TestClient, round_id: int, golfer_id: int):
    return client.patch(
        "/rounds/golfer/", params={"round_id": round_id, "golfer_id": golfer_id}
    )


def test_update_round_golfer_link(league: League, session: Session, client_admin):
    response = reassign(client_admin, league.home_round_id, league.tournament_golfer_id)
    assert response.status_code == status.HTTP_200_OK

    session.rollback()
    links = session.exec(
        select(RoundGolferLink).where(RoundGolferLink.round_id == league.home_round_id)
    ).all()
    # The playing handicap carries over to the new golfer
    assert [(link.golfer_id, link.playing_handicap) for link in links] == [
        (league.tournament_golfer_id, 4)
    ]


@pytest.mark.parametrize(
    "round_key, golfer_key, code, detail",
    [
        ("missing", "tournament_golfer_id", 404, "Round not found"),
        ("home_round_id", "missing", 404, "Golfer not found"),
        (
            "home_round_id",
            "home_golfer_id",
            409,
            "Golfer already assigned to this round",
        ),
    ],
)
def test_update_round_golfer_link_errors(
    league: League, client_admin, round_key, golfer_key, code, detail
):
    ids = {**vars(league), "missing": 99999}
    response = reassign(client_admin, ids[round_key], ids[golfer_key])
    assert response.status_code == code
    assert response.json()["detail"] == detail


def test_update_round_golfer_link_requires_single_golfer(
    league: League, session: Session, client_admin
):
    session.add(
        RoundGolferLink(round_id=league.home_round_id, golfer_id=league.away_golfer_id)
    )
    session.commit()
    response = reassign(client_admin, league.home_round_id, league.tournament_golfer_id)
    assert response.status_code == status.HTTP_409_CONFLICT
    assert response.json()["detail"] == "Expected 1 round-golfer link, found 2"


# --- Changing a golfer's playing handicap --------------------------------------


def set_handicap(client: TestClient, round_id: int, golfer_id: int, handicap: int):
    return client.patch(
        "/rounds/playing-handicap/",
        params={
            "round_id": round_id,
            "golfer_id": golfer_id,
            "playing_handicap": handicap,
        },
    )


def test_update_playing_handicap(league: League, session: Session, client_admin):
    response = set_handicap(
        client_admin, league.home_round_id, league.home_golfer_id, 18
    )
    assert response.status_code == status.HTTP_200_OK

    session.rollback()
    session.expire_all()
    link = session.exec(
        select(RoundGolferLink).where(RoundGolferLink.round_id == league.home_round_id)
    ).one()
    assert link.playing_handicap == 18

    # Hole results are recalculated with the new handicap (round is from 2024)
    ahs = APLHandicapSystem()
    for hole_result in session.exec(
        select(HoleResult).where(HoleResult.round_id == league.home_round_id)
    ).all():
        hole = hole_result.hole
        strokes = ahs.compute_hole_handicap_strokes(hole.stroke_index, 18)
        assert hole_result.handicap_strokes == strokes
        assert hole_result.net_score == hole_result.gross_score - strokes
        assert hole_result.adjusted_gross_score == (
            ahs.compute_hole_adjusted_gross_score(
                hole.par, hole.stroke_index, hole_result.gross_score, 18
            )
        )


@pytest.mark.parametrize(
    "round_key, golfer_key, handicap, code, detail",
    [
        ("missing", "home_golfer_id", 10, 404, "Round not found"),
        ("home_round_id", "missing", 10, 404, "Golfer not found"),
        (
            "home_round_id",
            "away_golfer_id",
            10,
            400,
            "Golfer is not assigned to this round",
        ),
        ("home_round_id", "home_golfer_id", 4, 409, "Playing handicap is already 4"),
    ],
)
def test_update_playing_handicap_errors(
    league: League, client_admin, round_key, golfer_key, handicap, code, detail
):
    ids = {**vars(league), "missing": 99999}
    response = set_handicap(client_admin, ids[round_key], ids[golfer_key], handicap)
    assert response.status_code == code
    assert response.json()["detail"] == detail


# --- Pinned before moving round logic into a service (#302) ---------------------


@pytest.mark.parametrize(
    "method, url, detail",
    [
        ("get", "/rounds/99999", "Round not found"),
        ("patch", "/rounds/99999", "Round not found"),
        ("delete", "/rounds/99999", "Round not found"),
        ("get", "/rounds/hole_results/99999", "Hole result not found"),
        ("patch", "/rounds/hole_results/99999", "Hole result not found"),
        ("delete", "/rounds/hole_results/99999", "Hole result not found"),
    ],
)
def test_not_found_details(client_admin, method: str, url: str, detail: str):
    response = client_admin.request(method, url, json={})
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json() == {"detail": detail}


def test_update_playing_handicap_before_2022_uses_legacy_system(
    league: League, session: Session, client_admin
):
    round_db = session.get(Round, league.home_round_id)
    round_db.date_played = datetime(2021, 6, 1, tzinfo=timezone.utc)
    session.add(round_db)
    for hole_result in session.exec(
        select(HoleResult).where(HoleResult.round_id == league.home_round_id)
    ).all():
        hole_result.gross_score = 10  # high enough for the systems to differ
        session.add(hole_result)
    session.commit()

    response = set_handicap(
        client_admin, league.home_round_id, league.home_golfer_id, 18
    )
    assert response.status_code == status.HTTP_200_OK

    session.rollback()
    session.expire_all()
    legacy, current = APLLegacyHandicapSystem(), APLHandicapSystem()
    adjusted, adjusted_current = [], []
    for hole_result in session.exec(
        select(HoleResult).where(HoleResult.round_id == league.home_round_id)
    ).all():
        hole = hole_result.hole
        strokes = legacy.compute_hole_handicap_strokes(hole.stroke_index, 18)
        assert hole_result.handicap_strokes == strokes
        adjusted.append(hole_result.adjusted_gross_score)
        adjusted_current.append(
            current.compute_hole_adjusted_gross_score(
                hole.par, hole.stroke_index, 10, 18
            )
        )
        assert hole_result.adjusted_gross_score == (
            legacy.compute_hole_adjusted_gross_score(
                hole.par, hole.stroke_index, 10, 18
            )
        )
    assert adjusted != adjusted_current  # the current system would differ


def test_update_round_golfer_link_keeps_playing_handicap(
    league: League, session: Session, client_admin
):
    response = client_admin.patch(
        "/rounds/golfer/",
        params={"round_id": league.home_round_id, "golfer_id": league.away_golfer_id},
    )
    assert response.status_code == status.HTTP_200_OK

    session.rollback()
    session.expire_all()
    link = session.exec(
        select(RoundGolferLink).where(RoundGolferLink.round_id == league.home_round_id)
    ).one()
    assert (link.golfer_id, link.playing_handicap) == (league.away_golfer_id, 4)
