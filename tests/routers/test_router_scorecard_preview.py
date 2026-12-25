"""A printed scorecard's strokes for any golfers, without teams (#489)."""

import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.models.golfer import Golfer, GolferAffiliation
from app.models.hole import Hole
from app.models.tee import Tee, TeeGender
from app.models.track import Track
from tests.league_fixture import League, set_playing_handicap

DATE = "2024-06-20T00:00:00Z"


@pytest.fixture()
def four(league: League, session: Session) -> list[int]:
    """Four golfers with playing handicaps 4, 7, 2 and 1 on the men's tee; the
    last two aren't on any team."""
    extra = [
        Golfer(name="Free Agent One", affiliation=GolferAffiliation.APL_EMPLOYEE),
        Golfer(name="Free Agent Two", affiliation=GolferAffiliation.APL_RETIREE),
    ]
    session.add_all(extra)
    session.commit()
    ids = [league.home_golfer_id, league.away_golfer_id, *(g.id for g in extra)]
    for golfer_id, handicap in zip(ids, [4, 7, 2, 1], strict=True):
        set_playing_handicap(session, league.mens_tee_id, golfer_id, handicap)
    return ids


def preview(client: TestClient, golfers: list[dict]):
    return client.post(
        "/handicaps/scorecard-preview", json={"date_played": DATE, "golfers": golfers}
    )


def strokes(golfer: dict) -> list[int]:
    return [hole["handicap_strokes"] for hole in golfer["holes"]]


def test_one_golfer(league: League, four, client_unauthorized: TestClient):
    response = preview(
        client_unauthorized, [{"golfer_id": four[0], "tee_id": league.mens_tee_id}]
    )

    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    (golfer,) = data["golfers"]
    assert golfer["golfer_name"] == "Home Golfer"
    assert golfer["tee_name"] == "Blue"
    assert golfer["handicap_index"] is not None
    assert golfer["playing_handicap"] == golfer["calculated_playing_handicap"] == 4
    assert strokes(golfer) == [1, 1, 1]
    assert data["side_holes"] == []
    assert data["track_id"] == league.track_id
    # The page is public: no contact details
    assert "email" not in golfer and "phone" not in golfer


def test_four_golfers_on_two_sides(league: League, four, client_unauthorized):
    response = preview(
        client_unauthorized,
        [
            {"golfer_id": four[0], "tee_id": league.mens_tee_id, "side": "A"},
            {"golfer_id": four[1], "tee_id": league.mens_tee_id, "side": "A"},
            {"golfer_id": four[2], "tee_id": league.mens_tee_id, "side": "B"},
            {"golfer_id": four[3], "tee_id": league.mens_tee_id, "side": "B"},
        ],
    )

    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert [g["playing_handicap"] for g in data["golfers"]] == [4, 7, 2, 1]
    assert [g["side"] for g in data["golfers"]] == ["A", "A", "B", "B"]
    # Side A (11) gives side B (3) eight strokes over three holes
    holes = data["side_holes"]
    assert [h["number"] for h in holes] == [1, 2, 3]
    assert sum(h["side_a_strokes"] for h in holes) > 0
    assert all(h["side_b_strokes"] == 0 for h in holes)


def test_sides_of_different_sizes(league: League, four, client_unauthorized):
    response = preview(
        client_unauthorized,
        [
            {"golfer_id": four[0], "tee_id": league.mens_tee_id, "side": "A"},
            {"golfer_id": four[1], "tee_id": league.mens_tee_id, "side": "A"},
            {"golfer_id": four[2], "tee_id": league.mens_tee_id, "side": "B"},
        ],
    )
    assert response.status_code == status.HTTP_200_OK
    assert len(response.json()["side_holes"]) == 3


def test_the_same_strokes_as_a_match_preview(
    league: League, four, session: Session, client_unauthorized: TestClient
):
    holes = session.exec(select(Hole).where(Hole.tee_id == league.mens_tee_id)).all()

    def round_input(team_id: int, golfer_id: int) -> dict:
        return {
            "team_id": team_id,
            "golfer_ids": [golfer_id],
            "course_id": league.course_id,
            "track_id": league.track_id,
            "tee_id": league.mens_tee_id,
            "holes": [{"hole_id": h.id, "gross_score": 0} for h in holes],
        }

    match = client_unauthorized.post(
        "/matches/preview",
        json={
            "home_team_id": league.home_team_id,
            "away_team_id": league.away_team_id,
            "date_played": DATE,
            "rounds": [
                round_input(league.home_team_id, four[0]),
                round_input(league.home_team_id, four[1]),
                round_input(league.away_team_id, four[2]),
                round_input(league.away_team_id, four[3]),
            ],
        },
    ).json()
    card = preview(
        client_unauthorized,
        [
            {"golfer_id": golfer_id, "tee_id": league.mens_tee_id, "side": side}
            for golfer_id, side in zip(four, "AABB", strict=True)
        ],
    ).json()

    assert [g["playing_handicap"] for g in card["golfers"]] == [
        r["playing_handicap"] for r in match["rounds"]
    ]
    assert [strokes(g) for g in card["golfers"]] == [
        [h["handicap_strokes"] for h in r["holes"]] for r in match["rounds"]
    ]
    assert [(h["side_a_strokes"], h["side_b_strokes"]) for h in card["side_holes"]] == [
        (h["home_team_handicap_strokes"], h["away_team_handicap_strokes"])
        for h in match["hole_results"]
    ]


def test_a_changed_handicap_changes_the_strokes(
    league: League, four, client_unauthorized
):
    data = preview(
        client_unauthorized,
        [{"golfer_id": four[0], "tee_id": league.mens_tee_id, "playing_handicap": 0}],
    ).json()
    (golfer,) = data["golfers"]
    assert golfer["playing_handicap"] == 0
    assert golfer["calculated_playing_handicap"] == 4
    assert strokes(golfer) == [0, 0, 0]


def test_different_tees_on_one_nine(league: League, four, client_unauthorized):
    data = preview(
        client_unauthorized,
        [
            {"golfer_id": four[0], "tee_id": league.mens_tee_id},
            {"golfer_id": four[1], "tee_id": league.ladies_tee_id},
        ],
    ).json()
    assert [g["tee_name"] for g in data["golfers"]] == ["Blue", "Red"]


def test_a_golfer_without_an_index(
    league: League, session: Session, client_unauthorized
):
    golfer = Golfer(name="New Golfer", affiliation=GolferAffiliation.APL_EMPLOYEE)
    session.add(golfer)
    session.commit()

    data = preview(
        client_unauthorized, [{"golfer_id": golfer.id, "tee_id": league.mens_tee_id}]
    ).json()
    (info,) = data["golfers"]
    assert info["handicap_index"] is None
    assert (
        info["playing_handicap"] is None and info["calculated_playing_handicap"] is None
    )
    assert strokes(info) == [0, 0, 0]

    # A handicap typed in gives strokes anyway
    data = preview(
        client_unauthorized,
        [{"golfer_id": golfer.id, "tee_id": league.mens_tee_id, "playing_handicap": 3}],
    ).json()
    assert strokes(data["golfers"][0]) == [1, 1, 1]


@pytest.fixture()
def back_nine_tee(league: League, session: Session) -> int:
    track = Track(name="Back", course_id=league.course_id)
    session.add(track)
    session.flush()
    tee = Tee(
        name="Blue",
        gender=TeeGender.MENS,
        rating=35.5,
        slope=125,
        par=12,
        color="blue",
        track_id=track.id,
    )
    session.add(tee)
    session.commit()
    return tee.id


def test_rejects(league: League, four, back_nine_tee: int, client_unauthorized):
    tee = league.mens_tee_id
    cases = [
        (
            [
                {"golfer_id": four[0], "tee_id": tee},
                {"golfer_id": four[0], "tee_id": tee},
            ],
            "Each golfer can be on the card once",
        ),
        (
            [
                {"golfer_id": four[0], "tee_id": tee},
                {"golfer_id": four[1], "tee_id": back_nine_tee},
            ],
            "Every golfer on a card plays the same nine",
        ),
        (
            [
                {"golfer_id": four[0], "tee_id": tee, "side": "A"},
                {"golfer_id": four[1], "tee_id": tee},
            ],
            "Give every golfer a side, or none",
        ),
        (
            [
                {"golfer_id": four[0], "tee_id": tee, "side": "A"},
                {"golfer_id": four[1], "tee_id": tee, "side": "A"},
            ],
            "Each side needs at least one golfer",
        ),
    ]
    for golfers, detail in cases:
        response = preview(client_unauthorized, golfers)
        assert response.status_code == status.HTTP_400_BAD_REQUEST, detail
        assert response.json()["detail"] == detail


@pytest.mark.parametrize(
    "golfers",
    [
        [],
        [{"golfer_id": i, "tee_id": 1} for i in range(1, 6)],
        [{"golfer_id": 1, "tee_id": 1, "playing_handicap": 99}],
        [{"golfer_id": 1, "tee_id": 1, "side": "C"}],
    ],
    ids=["no golfers", "five golfers", "handicap out of range", "a third side"],
)
def test_rejects_malformed(golfers, client_unauthorized: TestClient):
    response = preview(client_unauthorized, golfers)
    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


@pytest.mark.parametrize("missing", ["golfer", "tee"])
def test_not_found(league: League, four, missing, client_unauthorized):
    golfer = {
        "golfer_id": 99999 if missing == "golfer" else four[0],
        "tee_id": 99999 if missing == "tee" else league.mens_tee_id,
    }
    response = preview(client_unauthorized, [golfer])
    assert response.status_code == status.HTTP_404_NOT_FOUND
