import pytest

from app.utilities.apl_legacy_handicap_system import APLLegacyHandicapSystem


@pytest.mark.parametrize(
    "par, stroke_index, course_handicap, max_score",
    [
        (4, 7, 30, 10),
        (4, 7, 25, 10),
        (4, 7, 20, 10),
        (4, 7, 19, 9),
        (4, 7, 15, 9),
        (4, 7, 14, 8),
        (4, 7, 10, 8),
        (4, 7, 9, 7),
        (4, 7, 5, 7),
        (4, 7, 4, 6),
        (4, 7, 0, 6),
        (4, 7, -1, 6),
        (4, 1, 4, 6),
        (4, 9, 4, 6),
        (5, 9, 4, 7),
        (3, 9, 4, 5),
    ],
)
def test_compute_hole_maximum_score(par, stroke_index, course_handicap, max_score):
    alhs = APLLegacyHandicapSystem()
    assert (
        alhs.compute_hole_maximum_score(par, stroke_index, course_handicap) == max_score
    )


@pytest.mark.parametrize(
    "stroke_index, course_handicap, handicap_strokes",
    [
        (5, 30, 4),
        (5, 27, 3),
        (5, 21, 3),
        (5, 18, 2),
        (5, 12, 2),
        (5, 9, 1),
        (5, 3, 1),
        (5, 2, 0),
        (5, 0, 0),
        (5, -2, 0),
        (5, -6, 0),
        (5, -7, -1),
        (18, -1, -1),
        (17, -1, -1),
        (16, -1, 0),
        (16, -2, -1),
    ],
)
def test_compute_hole_handicap_strokes(stroke_index, course_handicap, handicap_strokes):
    alhs = APLLegacyHandicapSystem()
    assert (
        alhs.compute_hole_handicap_strokes(stroke_index, course_handicap)
        == handicap_strokes
    )


@pytest.mark.parametrize(
    "par, stroke_index, score, course_handicap, adjusted_score",
    [
        (4, 7, 8, 16, 8),
        (4, 7, 11, 20, 10),
        (4, 7, 11, 15, 9),
        (4, 7, 11, 10, 8),
        (4, 7, 11, 5, 7),
        (4, 7, 11, 4, 6),
        (5, 7, 11, 15, 9),
        (5, 7, 11, 2, 7),
        (4, 1, 11, 1, 6),
        (4, 9, 11, 1, 6),
    ],
)
def test_compute_hole_adjusted_gross_score(
    par, stroke_index, score, course_handicap, adjusted_score
):
    alhs = APLLegacyHandicapSystem()
    assert (
        alhs.compute_hole_adjusted_gross_score(
            par, stroke_index, score, course_handicap=course_handicap
        )
        == adjusted_score
    )


@pytest.mark.parametrize(
    "course_par, course_rating, course_slope, handicap_index, course_handicap",
    [
        (72, 73.1, 132, 12, 15.12),
        # (36, 36.7, 123, 4.2, 5),  # TODO: Move to playing handicap test
        # (36, 34.7, 134, 13.1, 15),  # TODO: Move to playing handicap test
    ],
)
def test_compute_course_handicap(
    course_par, course_rating, course_slope, handicap_index, course_handicap
):
    alhs = APLLegacyHandicapSystem()
    assert (
        pytest.approx(
            alhs.compute_course_handicap(
                course_par, course_rating, course_slope, handicap_index
            ),
            abs=1e-2,
        )
        == course_handicap
    )


@pytest.mark.parametrize(
    "course_rating, course_slope, adj_gross_score, pcc, score_diff",
    [
        (70.9, 121, 83, 0, 11.3),
        (70.9, 121, 82, 0, 10.4),
        (68.7, 115, 92, 0, 22.9),
        (68.7, 115, 92, -0.5, 23.4),
        (68.7, 115, 92, 1.5, 21.4),
        (71.1, 124, 73, 0, 1.7),
        (71.1, 122, 71, 0, -0.1),
        (71.1, 122, 68, 0, -2.9),
        (70.6, 133, 68, 0, -2.2),
    ],
)
def test_compute_score_differential(
    course_rating, course_slope, adj_gross_score, pcc, score_diff
):
    alhs = APLLegacyHandicapSystem()
    assert (
        alhs.compute_score_differential(
            course_rating, course_slope, adj_gross_score, pcc
        )
        == score_diff
    )


@pytest.mark.parametrize(
    "records, handicap_index",
    [
        ([4.5, 5.6, 3.4, 8.7, 6.8, 10.2, 4.3, 8.8, 6.2, 4.8], 4.3),
        ([13.4, 16.7, 21.2, 13.9], 13.1),
        ([13.4], 12.8),
        ([13.4, 16.7], 12.8),
        ([13.4, 16.7, 12.5], 12.0),
        ([13.4, 16.7, 12.5, 13.0], 12.2),
        ([13.4, 16.7, 12.5, 13.0, 14.4], 12.2),
        ([13.4, 16.7, 12.5, 13.0, 14.4, 11.9], 11.9),
        ([13.4, 16.7, 12.5, 13.0, 14.4, 11.9, 12.9], 11.9),
        ([13.4, 16.7, 12.5, 13.0, 14.4, 11.9, 12.9, 14.4], 12.0),
        ([13.4, 16.7, 12.5, 13.0, 14.4, 11.9, 12.9, 14.4, 14.2], 12.0),
        ([13.4, 16.7, 12.5, 13.0, 14.4, 11.9, 12.9, 14.4, 14.2, 9.7], 11.5),
        ([13.4, 16.7, 12.5, 13.0, 14.4, 11.9, 12.9, 14.4, 14.2, 9.7, 13.2], 11.5),
    ],
)
def test_compoute_handicap_index(records, handicap_index):
    alhs = APLLegacyHandicapSystem()
    assert alhs.compute_handicap_index(records) == handicap_index


def test_maximum_handicap_index():
    alhs = APLLegacyHandicapSystem()
    assert alhs.maximum_handicap_index == 30.0


@pytest.mark.parametrize(
    "par, rating, slope, handicap_index, playing_handicap",
    [
        # 8.4 x 125/113 - 0.5 = 8.79
        (36, 35.5, 125, 8.4, 9),
        # Exactly .5 rounds up (D2): 113/113 x 8.5 + 0 = 8.5
        (36, 36.0, 113, 8.5, 9),
        (36, 36.0, 113, 9.5, 10),
        # Negative .5 rounds toward +infinity, as Math.round does
        (36, 36.0, 113, -2.5, -2),
        (36, 36.0, 113, -2.6, -3),
        # Rating below par lowers the handicap: 0 + (34.5 - 36) = -1.5
        (36, 34.5, 113, 0.0, -1),
        (36, 36.0, 113, 0.0, 0),
        (36, 36.0, 113, 30.0, 30),
        # No established index
        (36, 36.0, 113, None, None),
    ],
)
def test_compute_playing_handicap(par, rating, slope, handicap_index, playing_handicap):
    alhs = APLLegacyHandicapSystem()
    assert (
        alhs.compute_playing_handicap(
            par=par, rating=rating, slope=slope, handicap_index=handicap_index
        )
        == playing_handicap
    )


@pytest.mark.parametrize(
    "handicap_index, allowance, playing_handicap",
    [
        # 10.0 x 0.7 = 7.0
        (10.0, 0.7, 7),
        # 12.5 x 0.7 = 8.75
        (12.5, 0.7, 9),
        # 5.0 x 0.7 = 3.5, half up
        (5.0, 0.7, 4),
        (5.0, 1.0, 5),
        (None, 0.7, None),
    ],
)
def test_compute_playing_handicap_with_allowance(
    handicap_index, allowance, playing_handicap
):
    alhs = APLLegacyHandicapSystem()
    assert (
        alhs.compute_playing_handicap(
            par=36,
            rating=36.0,
            slope=113,
            handicap_index=handicap_index,
            allowance=allowance,
        )
        == playing_handicap
    )
