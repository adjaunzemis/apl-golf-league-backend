from datetime import datetime, timezone

import pytest

from app.models.hole_result import HoleResultData, HoleResultValidationResponse
from app.models.round import RoundResults, RoundValidationResponse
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


def scored(gross: list[int], net: list[int]) -> RoundValidationResponse:
    return RoundValidationResponse.model_construct(
        holes=[
            HoleResultValidationResponse.model_construct(
                number=number, par=4, gross_score=g, net_score=n
            )
            for number, (g, n) in enumerate(zip(gross, net, strict=True), start=1)
        ]
    )


def test_team_round_best_two():
    team = tournament_scoring.team_round(
        1,
        2,
        [scored([5, 4], [4, 4]), scored([3, 6], [3, 5]), scored([4, 5], [2, 5])],
        2,
        2,
    )
    assert (team.team_id, team.track_id, team.par) == (1, 2, 16)
    assert [(h.gross_score, h.net_score) for h in team.holes] == [(7, 5), (9, 9)]
    assert (team.gross_score, team.net_score) == (16, 14)


def test_team_round_sums_every_score():
    team = tournament_scoring.team_round(
        1, 2, [scored([5], [4]), scored([3], [3])], None
    )
    assert (team.par, team.gross_score, team.net_score) == (4, 8, 7)


def test_team_round_waits_for_every_score():
    team = tournament_scoring.team_round(
        1, 2, [scored([5, 0], [4, 0]), scored([3, 4], [3, 4])], 1
    )
    assert [h.gross_score for h in team.holes] == [3, None]
    assert team.gross_score is None


def test_team_round_so_far():
    """The team score so far counts only holes with a team score (#488), in
    any order."""
    team = tournament_scoring.team_round(
        1,
        2,
        [scored([0, 5, 4], [0, 4, 4]), scored([3, 0, 5], [3, 0, 4])],
        1,
    )
    assert team.holes_complete == [3]
    assert (team.par_so_far, team.gross_score_so_far, team.net_score_so_far) == (
        4,
        4,
        4,
    )
    assert team.gross_score is None


def test_team_round_so_far_without_scores():
    team = tournament_scoring.team_round(1, 2, [scored([0, 0], [0, 0])], None)
    assert team.holes_complete == []
    assert (team.par_so_far, team.gross_score_so_far, team.net_score_so_far) == (
        0,
        0,
        0,
    )


def test_team_round_so_far_complete():
    team = tournament_scoring.team_round(
        1, 2, [scored([5, 4], [4, 4]), scored([3, 6], [3, 5])], 1
    )
    assert team.holes_complete == [1, 2]
    assert (team.gross_score_so_far, team.net_score_so_far) == (
        team.gross_score,
        team.net_score,
    )
