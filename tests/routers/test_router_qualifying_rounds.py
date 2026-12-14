"""Qualifying scores computed on the server, and who may change them (#437)."""

import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.models.golfer import Golfer, GolferAffiliation
from app.models.qualifying_score import QualifyingScore
from app.models.user import User


@pytest.fixture()
def golfer(session: Session) -> Golfer:
    golfer = Golfer(name="Qualifier", affiliation=GolferAffiliation.APL_EMPLOYEE)
    session.add(golfer)
    session.commit()
    return golfer


@pytest.fixture()
def client_editor(client_as) -> TestClient:
    """Logged in and allowed to edit flights and tournaments, but not an admin."""
    return client_as(
        User(
            username="editor",
            is_admin=False,
            edit_flights=True,
            edit_tournaments=True,
            disabled=False,
        )
    )


def round_body(golfer_id: int, **overrides) -> dict:
    body = {
        "golfer_id": golfer_id,
        "date_played": "2026-07-01",
        "course_name": "Pine Hollow",
        "track_name": "Front",
        "tee_name": "White",
        "tee_gender": "MENS",
        "tee_rating": 35.4,
        "tee_slope": 124,
        "holes": [{"par": 4, "gross_score": 5}] * 9,
        "comment": None,
    }
    return {**body, **overrides}


def test_preview(golfer: Golfer, client_admin: TestClient):
    response = client_admin.post(
        "/handicaps/qualifying-score/preview", json=round_body(golfer.id)
    )
    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert (data["tee_par"], data["adjusted_gross_score"]) == (36, 45)
    # 113 / 124 x (45 - 35.4) = 8.748
    assert data["score_differential"] == 8.7
    assert data["date_played"].startswith("2026-07-01T04:00:00")


def test_create_round(golfer: Golfer, session: Session, client_admin: TestClient):
    response = client_admin.post(
        "/handicaps/qualifying-score/round", json=round_body(golfer.id)
    )
    assert response.status_code == status.HTTP_201_CREATED
    data = response.json()
    assert (data["year"], data["gross_score"], data["type"]) == (
        2026,
        45,
        "Qualifying Round",
    )
    session.rollback()
    assert session.get(QualifyingScore, data["id"]) is not None


def test_create_official_index(golfer: Golfer, session: Session, client_admin):
    response = client_admin.post(
        "/handicaps/qualifying-score/official-index",
        json={
            "golfer_id": golfer.id,
            "handicap_index": 9.0,
            "date_played": "2026-03-01",
        },
    )
    assert response.status_code == status.HTTP_201_CREATED
    assert [s["score_differential"] for s in response.json()] == [4.5, 4.5]
    session.rollback()
    assert session.get(Golfer, golfer.id).handicap_index is not None


@pytest.mark.parametrize(
    "overrides",
    [
        {"holes": [{"par": 4, "gross_score": 5}] * 8},
        {"holes": [{"par": 4, "gross_score": 0}] * 9},
        {"tee_slope": 50},
        {"tee_rating": 0},
        {"date_played": "2026-07-01T10:00:00"},
    ],
)
def test_round_rejects_bad_input(golfer: Golfer, client_admin, overrides):
    response = client_admin.post(
        "/handicaps/qualifying-score/round", json=round_body(golfer.id, **overrides)
    )
    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


def test_unknown_golfer(client_admin: TestClient):
    response = client_admin.post(
        "/handicaps/qualifying-score/round", json=round_body(99999)
    )
    assert response.status_code == status.HTTP_404_NOT_FOUND


@pytest.mark.parametrize(
    "method, url, body",
    [
        ("post", "/handicaps/qualifying-score/preview", "round"),
        ("post", "/handicaps/qualifying-score/round", "round"),
        ("post", "/handicaps/qualifying-score/official-index", "index"),
        ("post", "/handicaps/qualifying-score/", "score"),
        ("delete", "/handicaps/qualifying-score/1", None),
    ],
)
def test_only_admins_change_qualifying_scores(
    golfer: Golfer, session: Session, client_editor: TestClient, method, url, body
):
    json = {
        "round": round_body(golfer.id),
        "index": {
            "golfer_id": golfer.id,
            "handicap_index": 9.0,
            "date_played": "2026-03-01",
        },
        "score": {
            "golfer_id": golfer.id,
            "year": 2026,
            "type": "QUALIFYING_ROUND",
            "score_differential": 10.0,
            "date_updated": "2026-05-01T00:00:00Z",
        },
    }.get(body)
    response = client_editor.request(method, url, json=json)
    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert session.exec(select(QualifyingScore)).all() == []
