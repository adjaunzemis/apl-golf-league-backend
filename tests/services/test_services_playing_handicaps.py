"""Playing handicaps for a blank scorecard (#433)."""

from datetime import datetime, timezone

import pytest
from sqlmodel import Session

from app.exceptions import NotFoundError, ValidationError
from app.models.golfer import Golfer
from app.services import handicaps as handicaps_service
from tests.league_fixture import League, set_playing_handicap

DATE_PLAYED = datetime(2024, 6, 20, tzinfo=timezone.utc)


def test_get_playing_handicaps(league: League, session: Session):
    set_playing_handicap(session, league.mens_tee_id, league.home_golfer_id, 4)

    data = handicaps_service.get_playing_handicaps(
        session, league.mens_tee_id, [league.home_golfer_id], DATE_PLAYED
    )

    assert (data.tee_id, data.tee_name, data.par) == (league.mens_tee_id, "Blue", 12)
    assert data.allowance == 1.0
    (golfer,) = data.golfers
    assert golfer.golfer_id == league.home_golfer_id
    assert golfer.golfer_name == "Home Golfer"
    assert golfer.handicap_index == 3.6
    assert golfer.playing_handicap == 4
    # 4 doubled is 8 strokes over 18 indexes: one on each of holes 1-3
    assert [(h.number, h.par, h.stroke_index) for h in golfer.holes] == [
        (1, 4, 1),
        (2, 3, 2),
        (3, 5, 3),
    ]
    assert [h.handicap_strokes for h in golfer.holes] == [1, 1, 1]
    assert [h.max_strokes for h in golfer.holes] == [9, 7, 11]


def test_get_playing_handicaps_without_index(league: League, session: Session):
    # The fixture's away golfer has no handicap index
    data = handicaps_service.get_playing_handicaps(
        session, league.mens_tee_id, [league.away_golfer_id], DATE_PLAYED
    )

    (golfer,) = data.golfers
    assert golfer.handicap_index is None
    assert golfer.playing_handicap is None
    assert [h.handicap_strokes for h in golfer.holes] == [0, 0, 0]
    assert [h.max_strokes for h in golfer.holes] == [8, 6, 10]


def test_get_playing_handicaps_keeps_golfer_order(league: League, session: Session):
    golfer_ids = [league.away_golfer_id, league.home_golfer_id]
    data = handicaps_service.get_playing_handicaps(
        session, league.mens_tee_id, golfer_ids, DATE_PLAYED
    )
    assert [g.golfer_id for g in data.golfers] == golfer_ids


def test_get_playing_handicaps_with_allowance(league: League, session: Session):
    set_playing_handicap(session, league.mens_tee_id, league.home_golfer_id, 10)
    golfer = session.get(Golfer, league.home_golfer_id)

    data = handicaps_service.get_playing_handicaps(
        session,
        league.mens_tee_id,
        [league.home_golfer_id],
        DATE_PLAYED,
        allowance=0.7,
    )

    assert data.allowance == 0.7
    expected = golfer.handicap_index * 125 / 113 * 0.7
    assert data.golfers[0].playing_handicap == int(expected + 0.5)


@pytest.mark.parametrize(
    "tee_id, golfer_ids, error, detail",
    [
        (99999, None, NotFoundError, r"Tee \(id=99999\) not found"),
        (None, [99999], NotFoundError, r"Golfer \(id=99999\) not found"),
        (None, [], ValidationError, "Give 1 to 8 golfers, not 0"),
    ],
)
def test_get_playing_handicaps_rejected(
    league: League, session: Session, tee_id, golfer_ids, error, detail
):
    with pytest.raises(error, match=detail):
        handicaps_service.get_playing_handicaps(
            session,
            tee_id or league.mens_tee_id,
            league_golfers(league) if golfer_ids is None else golfer_ids,
            DATE_PLAYED,
        )


def test_get_playing_handicaps_too_many_golfers(league: League, session: Session):
    with pytest.raises(ValidationError, match="not 9"):
        handicaps_service.get_playing_handicaps(
            session, league.mens_tee_id, [league.home_golfer_id] * 9, DATE_PLAYED
        )


def league_golfers(league: League) -> list[int]:
    return [league.home_golfer_id]
