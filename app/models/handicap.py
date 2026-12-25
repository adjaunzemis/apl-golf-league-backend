from datetime import datetime, timezone
from typing import Literal

from sqlmodel import Field, Relationship

from app.models.base import APLGLBaseModel
from app.models.golfer import Golfer
from app.models.round import Round, RoundSummary, RoundType, ScoringType


class HandicapIndexBase(APLGLBaseModel):
    golfer_id: int = Field(foreign_key="golfer.id")
    round_id: int = Field(foreign_key="round.id")
    date_posted: datetime = Field(default=datetime.now(timezone.utc))
    round_number: int = Field(default=1)
    handicap_index: float = Field(default=None)


class HandicapIndex(HandicapIndexBase, table=True):
    id: int = Field(default=None, primary_key=True)
    golfer: Golfer = Relationship()
    round: Round = Relationship()


class HandicapIndexCreate(HandicapIndexBase):
    pass


class HandicapIndexUpdate(APLGLBaseModel):
    golfer_id: int | None = None
    round_id: int | None = None
    date_posted: datetime | None = None
    round_number: int | None = None
    handicap_index: float | None = None


class HandicapIndexRead(HandicapIndexBase):
    id: int


class ScoringRecordRound(APLGLBaseModel):
    golfer_id: int
    golfer_name: str
    round_id: int | None
    date_played: datetime
    round_type: RoundType
    scoring_type: ScoringType
    course_name: str | None
    track_name: str | None
    tee_name: str | None
    tee_par: int | None
    tee_rating: float | None
    tee_slope: int | None
    playing_handicap: int | None
    gross_score: int | None
    adjusted_gross_score: int | None
    net_score: int | None
    score_differential: float
    handicap_index: float | None


class HandicapIndexData(APLGLBaseModel):
    active_date: str
    active_handicap_index: float | None = None
    active_rounds: list[RoundSummary] = Field(default_factory=list)
    pending_handicap_index: float | None = None
    pending_rounds: list[RoundSummary] = Field(default_factory=list)


class GolferHandicapIndex(APLGLBaseModel):
    """A golfer's latest handicap index (None if they have none yet)."""

    golfer_id: int
    handicap_index: float | None


class HandicapUpdateStarted(APLGLBaseModel):
    """A handicap update accepted to run in the background."""

    golfer_id: int | None
    update_end: datetime
    prior_update_end: datetime
    force_update: bool
    dry_run: bool


class HolePlayingInfo(APLGLBaseModel):
    """What a golfer plays a hole with: handicap strokes and the most strokes
    the league allows (2 x par + strokes)."""

    hole_id: int
    number: int
    par: int
    stroke_index: int
    handicap_strokes: int
    max_strokes: int


class GolferPlayingHandicap(APLGLBaseModel):
    """A golfer's playing handicap on a tee, with strokes for each hole."""

    golfer_id: int
    golfer_name: str
    handicap_index: float | None
    playing_handicap: int | None = Field(
        description="None without an established handicap index"
    )
    holes: list[HolePlayingInfo]


ScorecardSide = Literal["A", "B"]


class ScorecardPreviewGolferInput(APLGLBaseModel):
    """A golfer on a scorecard preview (#489), on their own tee."""

    golfer_id: int
    tee_id: int
    playing_handicap: int | None = Field(
        default=None,
        ge=-10,
        le=54,
        description="Replaces the calculated playing handicap, e.g. one typed in",
    )
    side: ScorecardSide | None = Field(
        default=None, description="Give every golfer a side, or none"
    )


class ScorecardPreviewInput(APLGLBaseModel):
    """One to four golfers from anywhere in the league, for a printed card."""

    date_played: datetime
    golfers: list[ScorecardPreviewGolferInput] = Field(min_length=1, max_length=4)


class ScorecardPreviewGolfer(GolferPlayingHandicap):
    """A golfer's strokes on a preview. `playing_handicap` is the one used: the
    one given, or else the calculated one, which is returned as well."""

    tee_id: int
    tee_name: str
    side: ScorecardSide | None = None
    calculated_playing_handicap: int | None = Field(
        description="From the handicap index; None without one"
    )


class ScorecardSideHole(APLGLBaseModel):
    """Each side's team strokes on a hole, as in a match."""

    number: int
    side_a_strokes: int
    side_b_strokes: int


class ScorecardPreview(APLGLBaseModel):
    """Strokes for a printed card of any golfers; nothing is saved (#489)."""

    date_played: datetime
    track_id: int
    golfers: list[ScorecardPreviewGolfer]
    side_holes: list[ScorecardSideHole] = Field(
        default_factory=list, description="Empty without sides"
    )


class TeePlayingHandicaps(APLGLBaseModel):
    """Playing handicaps for golfers on a tee, for a blank scorecard."""

    tee_id: int
    tee_name: str
    par: int
    rating: float
    slope: float
    date_played: datetime
    allowance: float
    golfers: list[GolferPlayingHandicap]
