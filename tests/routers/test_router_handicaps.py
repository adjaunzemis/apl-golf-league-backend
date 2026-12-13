"""Qualifying score endpoints of the handicaps router."""

from datetime import datetime, timezone

import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.models.golfer import Golfer, GolferAffiliation
from app.models.handicap import HandicapIndex
from app.models.qualifying_score import QualifyingScore, QualifyingScoreType
from app.utilities.apl_handicap_system import APLHandicapSystem
from app.utilities.apl_legacy_handicap_system import APLLegacyHandicapSystem


@pytest.fixture()
def golfer(session: Session) -> Golfer:
    golfer = Golfer(name="Qualifier", affiliation=GolferAffiliation.APL_EMPLOYEE)
    session.add(golfer)
    session.commit()
    return golfer


def qualifying_score(golfer_id: int, differential: float, year: int = 2024) -> dict:
    return {
        "golfer_id": golfer_id,
        "year": year,
        "type": QualifyingScoreType.QUALIFYING_ROUND,
        "score_differential": differential,
        "date_updated": "2024-05-01T00:00:00Z",
        "date_played": "2024-05-01T00:00:00Z",
        "course_name": "Course",
    }


@pytest.fixture()
def existing_score(session: Session, golfer: Golfer) -> QualifyingScore:
    score = QualifyingScore(
        golfer_id=golfer.id,
        year=2024,
        type=QualifyingScoreType.QUALIFYING_ROUND,
        score_differential=20.0,
        date_updated=datetime(2024, 4, 1, tzinfo=timezone.utc),
        date_played=datetime(2024, 4, 1, tzinfo=timezone.utc),
    )
    session.add(score)
    session.commit()
    return score


def test_read_qualifying_scores_none_for_year(
    existing_score, client_unauthorized: TestClient
):
    response = client_unauthorized.get("/handicaps/", params={"year": 2023})
    assert response.status_code == status.HTTP_200_OK
    assert response.json() == []


def test_read_qualifying_scores(existing_score, client_unauthorized: TestClient):
    response = client_unauthorized.get("/handicaps/", params={"year": 2024})
    assert response.status_code == status.HTTP_200_OK
    (score,) = response.json()
    assert score["golfer_name"] == "Qualifier"
    assert score["score_differential"] == 20.0


def test_create_qualifying_score_first_score(
    golfer: Golfer, session: Session, client_admin: TestClient
):
    response = client_admin.post(
        "/handicaps/qualifying-score/", json=qualifying_score(golfer.id, 15.0)
    )
    assert response.status_code == status.HTTP_201_CREATED

    session.rollback()  # committed changes survive a rollback
    session.expire_all()
    assert session.get(QualifyingScore, response.json()["id"]) is not None
    # A single qualifying score doesn't set a handicap index
    assert session.get(Golfer, golfer.id).handicap_index is None


def test_create_qualifying_score_updates_handicap_index(
    existing_score, golfer: Golfer, session: Session, client_admin: TestClient
):
    response = client_admin.post(
        "/handicaps/qualifying-score/", json=qualifying_score(golfer.id, 10.0)
    )
    assert response.status_code == status.HTTP_201_CREATED

    session.rollback()
    session.expire_all()
    golfer_db = session.get(Golfer, golfer.id)
    expected = APLHandicapSystem().compute_handicap_index(record=[20.0, 10.0])
    assert golfer_db.handicap_index == expected
    assert golfer_db.handicap_index_updated is not None


def test_create_qualifying_score_unknown_golfer(client_admin: TestClient):
    response = client_admin.post(
        "/handicaps/qualifying-score/", json=qualifying_score(99999, 10.0)
    )
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json()["detail"] == "Qualifying score data invalid, no such golfer"


def test_read_qualifying_score(existing_score, client_unauthorized: TestClient):
    response = client_unauthorized.get(
        f"/handicaps/qualifying-score/{existing_score.id}"
    )
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["score_differential"] == 20.0


def test_read_qualifying_score_not_found(client_unauthorized: TestClient):
    response = client_unauthorized.get("/handicaps/qualifying-score/99999")
    assert response.status_code == status.HTTP_404_NOT_FOUND


def test_delete_qualifying_score(existing_score, session: Session, client_admin):
    score_id = existing_score.id
    response = client_admin.delete(f"/handicaps/qualifying-score/{score_id}")
    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert response.content == b""
    session.rollback()
    assert session.get(QualifyingScore, score_id) is None


def test_delete_qualifying_score_not_found(client_admin: TestClient):
    response = client_admin.delete("/handicaps/qualifying-score/99999")
    assert response.status_code == status.HTTP_404_NOT_FOUND


# --- Pinned before moving handicap logic into a service (#302) ------------------


def test_create_qualifying_score_legacy_handicapping(
    existing_score, golfer: Golfer, session: Session, client_admin: TestClient
):
    response = client_admin.post(
        "/handicaps/qualifying-score/",
        params={"use_legacy_handicapping": True},
        json=qualifying_score(golfer.id, 10.0),
    )
    assert response.status_code == status.HTTP_201_CREATED

    session.rollback()
    session.expire_all()
    # Both systems currently compute the same index from a record; this pins
    # that the flag is accepted and the legacy system is used without error
    expected = APLLegacyHandicapSystem().compute_handicap_index(record=[20.0, 10.0])
    assert session.get(Golfer, golfer.id).handicap_index == expected


@pytest.mark.parametrize(
    "method, url, detail",
    [
        ("get", "/handicaps/qualifying-score/99999", "Qualifying score not found"),
        ("delete", "/handicaps/qualifying-score/99999", "Qualifying score not found"),
        ("get", "/handicaps/99999", "No handicap history found for golfer"),
    ],
)
def test_not_found_details(client_admin: TestClient, method, url, detail):
    response = client_admin.request(method, url)
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json() == {"detail": detail}


def test_create_qualifying_score_unknown_golfer_detail(client_admin: TestClient):
    response = client_admin.post(
        "/handicaps/qualifying-score/", json=qualifying_score(99999, 10.0)
    )
    assert response.json() == {
        "detail": "Qualifying score data invalid, no such golfer"
    }


# --- Latest handicap index (#328) -------------------------------------------------


def test_read_golfer_handicap_index(league, session: Session, client_unauthorized):
    for round_id, day, index in [
        (league.home_round_id, 1, 12.0),
        (league.away_round_id, 2, 11.5),
    ]:
        session.add(
            HandicapIndex(
                golfer_id=league.home_golfer_id,
                round_id=round_id,
                date_posted=datetime(2024, 6, day, tzinfo=timezone.utc),
                handicap_index=index,
            )
        )
    session.commit()

    response = client_unauthorized.get(f"/handicaps/{league.home_golfer_id}")
    assert response.status_code == status.HTTP_200_OK
    assert response.json() == {
        "golfer_id": league.home_golfer_id,
        "handicap_index": 11.5,
    }


def test_read_golfer_handicap_index_without_history(league, client_unauthorized):
    response = client_unauthorized.get(f"/handicaps/{league.home_golfer_id}")
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json() == {"detail": "No handicap history found for golfer"}


# --- Playing handicaps (#433) --------------------------------------------------


def test_get_playing_handicaps(league, session: Session, client_unauthorized):
    from tests.league_fixture import set_playing_handicap

    set_playing_handicap(session, league.mens_tee_id, league.home_golfer_id, 4)
    response = client_unauthorized.get(
        "/handicaps/playing-handicaps",
        params={
            "tee_id": league.mens_tee_id,
            "golfer_ids": [league.home_golfer_id, league.away_golfer_id],
            "date_played": "2024-06-20T00:00:00Z",
        },
    )

    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert data["tee_id"] == league.mens_tee_id
    home, away = data["golfers"]
    assert home["playing_handicap"] == 4
    assert [h["handicap_strokes"] for h in home["holes"]] == [1, 1, 1]
    assert away["playing_handicap"] is None


def test_get_playing_handicaps_not_found(league, client_unauthorized):
    response = client_unauthorized.get(
        "/handicaps/playing-handicaps",
        params={"tee_id": 99999, "golfer_ids": [league.home_golfer_id]},
    )
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json()["detail"] == "Tee (id=99999) not found"


def test_get_playing_handicaps_requires_tee_and_golfers(client_unauthorized):
    response = client_unauthorized.get("/handicaps/playing-handicaps")
    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
