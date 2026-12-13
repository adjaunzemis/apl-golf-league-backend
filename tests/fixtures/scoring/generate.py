"""Writes the golden scoring fixtures in this folder (#432).

Each file pairs inputs with the outputs the backend's scoring rules give. The
tests in tests/test_golden_scoring_fixtures.py check that the rules still
produce them, so a rule change fails until the fixtures are deliberately
regenerated. While the frontend still has its own copies of these rules, its
tests can run them against the same files (#431).

Regenerate from the repository root, after an intended rule change:

    uv run python -m tests.fixtures.scoring.generate
"""

import json
import random
from datetime import datetime, timezone
from pathlib import Path

from app.models.match import MatchValidationRequest
from app.services import scoring as scoring_service
from app.utilities.apl_handicap_system import APLHandicapSystem

FIXTURES = Path(__file__).parent
AHS = APLHandicapSystem()

TEES = [
    {"par": 36, "rating": 35.5, "slope": 125},
    {"par": 36, "rating": 34.0, "slope": 118},
    {"par": 35, "rating": 36.1, "slope": 131},
    {"par": 36, "rating": 36.0, "slope": 113},
    {"par": 34, "rating": 33.2, "slope": 105},
]
INDEXES = [None, -3.4, -2.5, -0.4, 0.0, 0.4, 2.5, 4.2, 8.4, 8.5, 10.2, 12.7]
INDEXES += [15.0, 19.9, 24.6, 30.0]


def playing_handicaps() -> list[dict]:
    return [
        tee
        | {
            "handicap_index": index,
            "playing_handicap": AHS.compute_playing_handicap(
                handicap_index=index, **tee
            ),
        }
        for tee in TEES
        for index in INDEXES
    ]


def hole_handicap_strokes() -> list[dict]:
    return [
        {
            "stroke_index": stroke_index,
            "playing_handicap": playing_handicap,
            "handicap_strokes": AHS.compute_hole_handicap_strokes(
                stroke_index, playing_handicap
            ),
        }
        for playing_handicap in range(-5, 26)
        for stroke_index in range(1, 19)
    ]


def max_hole_strokes() -> list[dict]:
    return [
        {
            "par": par,
            "handicap_strokes": strokes,
            "max_strokes": AHS.compute_hole_maximum_strokes(par, strokes),
        }
        for par in (3, 4, 5)
        for strokes in range(-1, 4)
    ]


def _random_match(rng: random.Random, stroke_indexes: list[int]) -> dict:
    pars = [rng.choice((3, 4, 4, 4, 5)) for _ in stroke_indexes]
    date_played = datetime(2024, 6, rng.randint(1, 28), tzinfo=timezone.utc)

    def round_request() -> dict:
        course_handicap = rng.choice((-2, -1)) if rng.random() < 0.1 else None
        if course_handicap is None:
            course_handicap = rng.randint(0, 20)
        holes = []
        for number, (par, stroke_index) in enumerate(
            zip(pars, stroke_indexes, strict=True), start=1
        ):
            strokes = AHS.compute_hole_handicap_strokes(stroke_index, course_handicap)
            maximum = AHS.compute_hole_maximum_strokes(par, strokes)
            gross = max(1, min(maximum, par + rng.choice((-1, 0, 0, 1, 1, 2, 3))))
            holes.append(
                {
                    "number": number,
                    "par": par,
                    "stroke_index": stroke_index,
                    "gross_score": gross,
                }
            )
        return {
            "date_played": date_played.isoformat(),
            "course_handicap": course_handicap,
            "holes": holes,
        }

    return {
        "home_team_rounds": [round_request(), round_request()],
        "away_team_rounds": [round_request(), round_request()],
    }


def match_results() -> list[dict]:
    """Seeded random two-a-side matches over nines with odd, even and mixed
    stroke indexes, with the backend's hole results and points."""
    rng = random.Random(431)
    nines = {
        "odd": list(range(1, 18, 2)),
        "even": list(range(2, 19, 2)),
        "mixed": list(range(1, 10)),
    }
    cases = []
    for index in range(30):
        kind = ("odd", "even", "mixed")[index % 3]
        stroke_indexes = nines[kind][:]
        rng.shuffle(stroke_indexes)
        request = _random_match(rng, stroke_indexes)
        response = scoring_service.validate_match(MatchValidationRequest(**request))
        assert response.is_valid
        cases.append(
            {
                "name": f"random {index} ({kind} stroke indexes)",
                "request": request,
                "hole_results": [
                    result.model_dump(mode="json") for result in response.hole_results
                ],
                "home_team_score": response.home_team_score,
                "away_team_score": response.away_team_score,
            }
        )
    return cases


def write(name: str, cases: list[dict]) -> None:
    """One case per line, so a rule change shows as a diff of the cases it
    changes."""
    lines = ",\n".join(json.dumps(case, separators=(",", ":")) for case in cases)
    with (FIXTURES / name).open("w", newline="\n") as f:
        f.write(f"[\n{lines}\n]\n")


if __name__ == "__main__":
    write("playing_handicaps.json", playing_handicaps())
    write("hole_handicap_strokes.json", hole_handicap_strokes())
    write("max_hole_strokes.json", max_hole_strokes())
    write("match_results.json", match_results())
