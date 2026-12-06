from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.models.golfer import GolferStatistics
from app.models.hole_result import HoleResultData
from app.models.match import MatchData
from app.models.round import RoundResults, RoundType
from app.models.tee import TeeGender
from app.utilities.golfer_statistics import (
    add_round,
    compute_golfer_statistics_for_matches,
    compute_golfer_statistics_for_rounds,
)

PARS = [4, 3, 5, 4]


def make_round(round_id: int, golfer_id: int, gross_scores: list[int]) -> RoundResults:
    holes = [
        HoleResultData(
            hole_result_id=round_id * 10 + number,
            round_id=round_id,
            hole_id=number,
            number=number,
            par=par,
            stroke_index=number,
            handicap_strokes=0,
            gross_score=gross,
            adjusted_gross_score=gross,
            net_score=gross,
        )
        for number, (par, gross) in enumerate(
            zip(PARS, gross_scores, strict=True), start=1
        )
    ]
    return RoundResults(
        round_id=round_id,
        team_id=1,
        round_type=RoundType.FLIGHT,
        date_played=datetime(2024, 6, 1, tzinfo=timezone.utc),
        date_updated=datetime(2024, 6, 1, tzinfo=timezone.utc),
        golfer_id=golfer_id,
        golfer_name=f"Golfer {golfer_id}",
        team_name="Team",
        course_id=1,
        course_name="Course",
        track_id=1,
        track_name="Track",
        tee_id=1,
        tee_name="Tee",
        tee_gender=TeeGender.MENS,
        tee_par=sum(PARS),
        tee_rating=35.0,
        tee_slope=120,
        tee_color="none",
        gross_score=sum(gross_scores),
        net_score=sum(gross_scores),
        holes=holes,
    )


def test_compute_golfer_statistics_for_rounds_counts_each_score_type():
    # par 4, 3, 5, 4 -> ace, albatross, eagle, birdie
    rounds = [
        make_round(1, golfer_id=1, gross_scores=[1, 3, 3, 3]),
        # par 4, 3, 5, 4 -> par, bogey, double bogey, other (+3)
        make_round(2, golfer_id=1, gross_scores=[4, 4, 7, 7]),
    ]
    rounds[0].holes[1].gross_score = 0  # albatross on a par 3 (par - 3)

    stats = compute_golfer_statistics_for_rounds(1, rounds)

    assert stats.num_rounds == 2
    assert stats.num_holes == 8
    assert stats.num_aces == 1
    assert stats.num_albatrosses == 1
    assert stats.num_eagles == 1
    assert stats.num_birdies == 1
    assert stats.num_pars == 1
    assert stats.num_bogeys == 1
    assert stats.num_double_bogeys == 1
    assert stats.num_others == 1
    assert stats.avg_gross_score == pytest.approx((10 + 22) / 2)
    assert stats.avg_net_score == pytest.approx((10 + 22) / 2)


def test_compute_golfer_statistics_for_rounds_ignores_other_golfers():
    rounds = [
        make_round(1, golfer_id=1, gross_scores=[4, 3, 5, 4]),
        make_round(2, golfer_id=2, gross_scores=[1, 1, 1, 1]),
    ]

    stats = compute_golfer_statistics_for_rounds(1, rounds)

    assert stats.num_rounds == 1
    assert stats.num_pars == 4
    assert stats.num_aces == 0


def test_compute_golfer_statistics_for_rounds_no_rounds():
    stats = compute_golfer_statistics_for_rounds(1, [])
    assert stats.num_rounds == 0
    assert stats.num_holes == 0
    assert stats.avg_gross_score == 0


def test_compute_golfer_statistics_for_matches():
    match = MatchData(
        match_id=1,
        home_team_id=1,
        home_team_name="Home",
        away_team_id=2,
        away_team_name="Away",
        flight_name="Flight",
        week=1,
        rounds=[
            make_round(1, golfer_id=1, gross_scores=[3, 3, 5, 4]),
            make_round(2, golfer_id=2, gross_scores=[4, 3, 5, 4]),
        ],
    )

    stats = compute_golfer_statistics_for_matches(1, [match])

    assert stats.num_rounds == 1
    assert stats.num_birdies == 1
    assert stats.num_pars == 3


# --- add_round (#382) -----------------------------------------------------------


def hole(par: int, gross: int, net: int | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        par=par, gross_score=gross, net_score=gross if net is None else net
    )


@pytest.mark.parametrize(
    "par, score, bucket",
    [
        (3, 1, "aces"),
        (4, 1, "aces"),
        (5, 2, "albatrosses"),
        (5, 3, "eagles"),
        (4, 3, "birdies"),
        (4, 4, "pars"),
        (4, 5, "bogeys"),
        (4, 6, "double_bogeys"),
        (4, 7, "others"),
    ],
)
def test_add_round_counts_buckets(par, score, bucket):
    stats = GolferStatistics(golfer_id=1, golfer_name="Golfer")
    add_round(stats, [hole(par, score)])
    counts = {
        name: getattr(stats.gross_scoring, f"num_{name}")
        for name in (
            "aces",
            "albatrosses",
            "eagles",
            "birdies",
            "pars",
            "bogeys",
            "double_bogeys",
            "others",
        )
    }
    assert counts == {name: int(name == bucket) for name in counts}


def test_add_round_averages_rounds_and_hole_types():
    stats = GolferStatistics(golfer_id=1, golfer_name="Golfer")
    add_round(stats, [hole(3, 4, 3), hole(4, 5, 4), hole(5, 6, 5)])
    add_round(stats, [hole(3, 2, 1), hole(4, 3, 2), hole(5, 4, 3)])

    assert (stats.num_rounds, stats.num_holes) == (2, 6)
    assert (stats.num_par_3_holes, stats.num_par_4_holes, stats.num_par_5_holes) == (
        2,
        2,
        2,
    )
    assert stats.gross_scoring.avg_score == 12.0
    assert stats.gross_scoring.avg_score_to_par == 0.0
    assert stats.gross_scoring.avg_par_3_score == 3.0
    assert stats.net_scoring.avg_score == 9.0
    assert stats.net_scoring.avg_par_5_score == 4.0


def test_add_round_without_holes():
    stats = GolferStatistics(golfer_id=1, golfer_name="Golfer")
    add_round(stats, [])
    assert (stats.num_rounds, stats.num_holes, stats.gross_scoring.avg_score) == (
        1,
        0,
        0.0,
    )
