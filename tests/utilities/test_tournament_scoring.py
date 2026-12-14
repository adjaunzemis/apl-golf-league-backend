from datetime import datetime, timezone

import pytest

from app.models.hole_result import HoleResultData
from app.models.round import RoundResults
from app.utilities import tournament_scoring


def golfer_round(gross: list[int], net: list[int]) -> RoundResults:
    return RoundResults.model_construct(
        gross_score=sum(gross),
        net_score=sum(net),
        holes=[
            HoleResultData.model_construct(number=number, gross_score=g, net_score=n)
            for number, (g, n) in enumerate(zip(gross, net, strict=True), start=1)
        ],
        date_played=datetime(2024, 7, 1, tzinfo=timezone.utc),
    )


ROUNDS = [
    golfer_round([5, 4, 5], [5, 4, 5]),
    golfer_round([4, 4, 4], [4, 4, 4]),
    golfer_round([6, 3, 6], [5, 2, 5]),
]


@pytest.mark.parametrize(
    "num_balls, expected",
    [
        (1, (11, 10)),
        (2, (25, 24)),
        (3, (41, 38)),
        (4, (41, 38)),  # fewer golfers than balls: every score counts
    ],
)
def test_best_ball_scores(num_balls, expected):
    assert tournament_scoring.best_ball_scores(ROUNDS, num_balls) == expected


def test_best_ball_picks_gross_and_net_separately():
    # The lowest gross and the lowest net on a hole can be different golfers
    rounds = [golfer_round([4], [4]), golfer_round([5], [3])]
    assert tournament_scoring.best_ball_scores(rounds) == (4, 3)


def test_best_ball_without_rounds():
    assert tournament_scoring.best_ball_scores([]) == (0, 0)


def test_individual_scores():
    assert tournament_scoring.individual_scores(ROUNDS[1:]) == (27, 24)
