"""Report of stored scores that differ from the current scoring rules (#432)."""

from datetime import datetime

from sqlmodel import Field

from app.models.base import APLGLBaseModel


class HoleResultMismatch(APLGLBaseModel):
    """A stored hole result whose handicap strokes, adjusted gross score or net
    score differ from what the rules give for its gross score."""

    round_id: int
    date_played: datetime
    golfer_id: int
    golfer_name: str
    playing_handicap: int
    hole_number: int
    par: int
    stroke_index: int
    gross_score: int
    stored_handicap_strokes: int | None
    expected_handicap_strokes: int
    stored_adjusted_gross_score: int | None
    expected_adjusted_gross_score: int
    stored_net_score: int | None
    expected_net_score: int


class MatchPointsMismatch(APLGLBaseModel):
    """A match whose stored points differ from the points its stored rounds
    give under the current match rules."""

    match_id: int
    flight_name: str
    week: int
    home_team_name: str
    away_team_name: str
    stored_home_score: float | None
    expected_home_score: float
    stored_away_score: float | None
    expected_away_score: float


class ScoringAuditReport(APLGLBaseModel):
    """Stored hole results and match points for a year, checked against the
    scoring rules. Read-only: nothing is changed."""

    year: int
    rounds_checked: int = 0
    rounds_skipped: int = Field(
        default=0, description="Rounds without a playing handicap"
    )
    hole_results_checked: int = 0
    hole_result_mismatches: list[HoleResultMismatch] = Field(default_factory=list)
    matches_checked: int = 0
    matches_skipped: int = Field(
        default=0,
        description=(
            "Matches without rounds for both teams, without a playing handicap, "
            "or whose rounds have different numbers of holes"
        ),
    )
    match_points_mismatches: list[MatchPointsMismatch] = Field(default_factory=list)
