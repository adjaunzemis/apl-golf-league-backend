"""The scoring rules still give the golden fixtures in tests/fixtures/scoring
(#432). After an intended rule change, regenerate them (see generate.py) and
review the diff."""

import pytest

from app.models.match import MatchValidationRequest
from app.services import scoring as scoring_service
from app.utilities.apl_handicap_system import APLHandicapSystem
from tests.utilities import load_fixture

AHS = APLHandicapSystem()


@pytest.mark.parametrize("case", load_fixture("scoring/playing_handicaps.json"))
def test_playing_handicaps(case: dict):
    assert (
        AHS.compute_playing_handicap(
            par=case["par"],
            rating=case["rating"],
            slope=case["slope"],
            handicap_index=case["handicap_index"],
        )
        == case["playing_handicap"]
    )


def test_hole_handicap_strokes():
    for case in load_fixture("scoring/hole_handicap_strokes.json"):
        assert (
            AHS.compute_hole_handicap_strokes(
                case["stroke_index"], case["playing_handicap"]
            )
            == case["handicap_strokes"]
        ), case


def test_max_hole_strokes():
    for case in load_fixture("scoring/max_hole_strokes.json"):
        assert (
            AHS.compute_hole_maximum_strokes(case["par"], case["handicap_strokes"])
            == case["max_strokes"]
        ), case


@pytest.mark.parametrize(
    "case",
    load_fixture("scoring/match_results.json"),
    ids=lambda case: case["name"],
)
def test_match_results(case: dict):
    response = scoring_service.validate_match(MatchValidationRequest(**case["request"]))

    assert response.is_valid
    assert [r.model_dump(mode="json") for r in response.hole_results] == case[
        "hole_results"
    ]
    assert response.home_team_score == case["home_team_score"]
    assert response.away_team_score == case["away_team_score"]
