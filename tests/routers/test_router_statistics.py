"""Golfer, flight and tournament statistics, pinned before #382 moves the
calculations out of the repositories.

The league fixture's rounds (pars 4, 3, 5 on holes 1-3):
- home golfer: 3, 3, 7 (birdie, par, double bogey)
- away golfer: 4, 1, 6 (par, ace, bogey)
- tournament golfer: 5, 4, 5 (bogey, bogey, par)
"""

from datetime import datetime, timezone

import pytest
from fastapi import status
from sqlmodel import Session, select

from app.models.golfer import Golfer
from app.models.hole import Hole
from app.models.hole_result import HoleResult
from app.models.round import RoundType
from app.models.tee import Tee
from tests.league_fixture import League, _add_round

COUNTS = (
    "aces",
    "albatrosses",
    "eagles",
    "birdies",
    "pars",
    "bogeys",
    "double_bogeys",
    "others",
)


def scoring(avg, to_par, par_3, par_4, par_5, **counts) -> dict:
    assert set(counts) <= set(COUNTS)
    return {
        "avg_score": avg,
        "avg_score_to_par": to_par,
        "avg_par_3_score": par_3,
        "avg_par_4_score": par_4,
        "avg_par_5_score": par_5,
        **{f"num_{name}": counts.get(name, 0) for name in COUNTS},
    }


def golfer_stats(golfer_id, name, rounds, gross, net=None) -> dict:
    return {
        "golfer_id": golfer_id,
        "golfer_name": name,
        "num_rounds": rounds,
        "num_holes": 3 * rounds,
        "num_par_3_holes": rounds,
        "num_par_4_holes": rounds,
        "num_par_5_holes": rounds,
        "gross_scoring": gross,
        "net_scoring": net or gross,
    }


HOME = scoring(13.0, 1.0, 3.0, 3.0, 7.0, birdies=1, pars=1, double_bogeys=1)
AWAY = scoring(11.0, -1.0, 1.0, 4.0, 6.0, aces=1, pars=1, bogeys=1)
TOURNAMENT = scoring(14.0, 2.0, 4.0, 5.0, 5.0, pars=1, bogeys=2)
NO_ROUNDS = scoring(0.0, 0.0, 0.0, 0.0, 0.0)


# --- Flights --------------------------------------------------------------------


def test_flight_statistics(league: League, client_unauthorized):
    response = client_unauthorized.get(f"/flights/statistics/{league.flight_id}")
    assert response.status_code == status.HTTP_200_OK
    # Sorted by average gross score
    assert response.json() == {
        "flight_id": league.flight_id,
        "golfers": [
            {
                **golfer_stats(league.away_golfer_id, "Away Golfer", 1, AWAY),
                "golfer_team_id": league.away_team_id,
                "golfer_team_role": "Player",
                "num_matches": 1,
                "points_won": 4.5,
                "avg_points_won": 4.5,
            },
            {
                **golfer_stats(league.home_golfer_id, "Home Golfer", 1, HOME),
                "golfer_team_id": league.home_team_id,
                "golfer_team_role": "Captain",
                "num_matches": 1,
                "points_won": 6.5,
                "avg_points_won": 6.5,
            },
        ],
    }


def test_flight_statistics_without_matches(league: League, client_unauthorized):
    response = client_unauthorized.get(f"/flights/statistics/{league.other_flight_id}")
    assert response.json() == {"flight_id": league.other_flight_id, "golfers": []}


# --- Tournaments ----------------------------------------------------------------


def test_tournament_statistics(league: League, client_unauthorized):
    response = client_unauthorized.get(
        f"/tournaments/statistics/{league.tournament_id}"
    )
    assert response.status_code == status.HTTP_200_OK
    assert response.json() == {
        "tournament_id": league.tournament_id,
        "golfers": [
            {
                **golfer_stats(
                    league.tournament_golfer_id, "Tournament Golfer", 1, TOURNAMENT
                ),
                "golfer_team_id": league.tournament_team_id,
                "golfer_team_role": "Captain",
            }
        ],
    }


# --- Golfers --------------------------------------------------------------------


@pytest.mark.parametrize(
    "golfer, name, gross",
    [
        ("home_golfer_id", "Home Golfer", HOME),
        ("away_golfer_id", "Away Golfer", AWAY),
        ("tournament_golfer_id", "Tournament Golfer", TOURNAMENT),
    ],
)
def test_golfer_statistics(league: League, client_unauthorized, golfer, name, gross):
    golfer_id = getattr(league, golfer)
    response = client_unauthorized.get(f"/golfers/{golfer_id}/statistics")
    assert response.status_code == status.HTTP_200_OK
    assert response.json() == golfer_stats(golfer_id, name, 1, gross)


def test_golfer_statistics_counts_net_scores(
    league: League, session: Session, client_unauthorized
):
    for result in session.exec(
        select(HoleResult).where(HoleResult.round_id == league.home_round_id)
    ):
        result.net_score = result.gross_score - 1
        session.add(result)
    session.commit()

    response = client_unauthorized.get(f"/golfers/{league.home_golfer_id}/statistics")
    # Net 2, 2, 6: eagle, birdie, bogey
    net = scoring(10.0, -2.0, 2.0, 2.0, 6.0, eagles=1, birdies=1, bogeys=1)
    assert response.json() == golfer_stats(
        league.home_golfer_id, "Home Golfer", 1, HOME, net
    )


@pytest.fixture()
def second_home_round(league: League, session: Session) -> None:
    """A 2023 round of pars for the home golfer."""
    tee = session.get(Tee, league.mens_tee_id)
    holes = {
        h.number: h for h in session.exec(select(Hole).where(Hole.tee_id == tee.id))
    }
    rnd = _add_round(
        session,
        tee,
        holes,
        session.get(Golfer, league.home_golfer_id),
        RoundType.FLIGHT,
        {1: 4, 2: 3, 3: 5},
        playing_handicap=4,
    )
    rnd.date_played = datetime(2023, 6, 1, tzinfo=timezone.utc)
    session.add(rnd)
    session.commit()


ALL_PARS = scoring(12.0, 0.0, 3.0, 4.0, 5.0, pars=3)


@pytest.mark.parametrize(
    "year, rounds, gross",
    [
        (
            None,
            2,
            scoring(12.5, 0.5, 3.0, 3.5, 6.0, birdies=1, pars=4, double_bogeys=1),
        ),
        (2024, 1, HOME),
        (2023, 1, ALL_PARS),
        (2022, 0, NO_ROUNDS),
    ],
)
def test_golfer_statistics_by_year(
    league: League, second_home_round, client_unauthorized, year, rounds, gross
):
    params = {} if year is None else {"year": year}
    response = client_unauthorized.get(
        f"/golfers/{league.home_golfer_id}/statistics", params=params
    )
    expected = golfer_stats(league.home_golfer_id, "Home Golfer", rounds, gross)
    assert response.json() == expected


def test_golfer_statistics_not_found(client_unauthorized):
    response = client_unauthorized.get("/golfers/99999/statistics")
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json() == {"detail": "Golfer not found"}
