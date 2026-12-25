from datetime import datetime

from sqlmodel import Field, Relationship

from app.models.base import APLGLBaseModel, DisplayEnum
from app.models.flight import Flight, FlightRead
from app.models.handicap import HolePlayingInfo
from app.models.hole_result import HoleResultValidationResponse
from app.models.match_round_link import MatchRoundLink
from app.models.round import (
    Round,
    RoundInput,
    RoundReadWithData,
    RoundResults,
    RoundValidationRequest,
    RoundValidationResponse,
)
from app.models.team import Team, TeamRead


class MatchBase(APLGLBaseModel):
    flight_id: int = Field(default=None, foreign_key="flight.id")
    week: int
    home_team_id: int = Field(default=None, foreign_key="team.id")
    away_team_id: int = Field(default=None, foreign_key="team.id")
    home_score: float | None = None
    away_score: float | None = None


class Match(MatchBase, table=True):
    id: int | None = Field(default=None, primary_key=True)
    flight: Flight = Relationship()
    home_team: Team = Relationship(
        sa_relationship_kwargs={"foreign_keys": "[Match.home_team_id]"}
    )
    away_team: Team = Relationship(
        sa_relationship_kwargs={"foreign_keys": "[Match.away_team_id]"}
    )
    rounds: list[Round] = Relationship(link_model=MatchRoundLink)


class MatchCreate(MatchBase):
    pass


class MatchUpdate(APLGLBaseModel):
    flight_id: int | None = None
    week: int | None = None
    home_team_id: int | None = None
    away_team_id: int | None = None
    home_score: float | None = None
    away_score: float | None = None


class MatchRead(MatchBase):
    id: int


class MatchReadWithData(MatchRead):
    flight: FlightRead = None
    home_team: TeamRead = None
    away_team: TeamRead = None
    rounds: list[RoundReadWithData] = Field(default_factory=list)


class MatchHoleWinner(DisplayEnum):
    """Indicates which team won the hole during the match."""

    HOME = "HOME"
    AWAY = "AWAY"
    TIE = "TIE"


class MatchHoleResult(APLGLBaseModel):
    """Container for results from a hole in a match."""

    home_team_gross_score: int
    home_team_net_score: int
    home_team_handicap_strokes: int
    away_team_gross_score: int
    away_team_net_score: int
    away_team_handicap_strokes: int
    winner: MatchHoleWinner


class MatchSummary(APLGLBaseModel):
    match_id: int
    home_team_id: int
    home_team_name: str
    away_team_id: int
    away_team_name: str
    flight_name: str
    week: int
    home_score: float | None = None
    away_score: float | None = None


class MatchData(MatchSummary):
    rounds: list[RoundResults] | None = Field(default_factory=list)
    hole_results: list[MatchHoleResult] = Field(
        default_factory=list,
        description=(
            "Team gross, handicap strokes, net and winner for each hole, from the "
            "stored rounds; empty if the match has no scored rounds (#435)"
        ),
    )
    winner: MatchHoleWinner | None = Field(
        default=None,
        description="The team with more points, or a tie; None until scored",
    )
    winner_team_id: int | None = Field(
        default=None, description="The winning team; None for a tie or until scored"
    )


class MatchDataWithCount(APLGLBaseModel):
    num_matches: int
    matches: list[MatchData]


class MatchValidationRequest(APLGLBaseModel):
    home_team_rounds: list[RoundValidationRequest]
    away_team_rounds: list[RoundValidationRequest]


class MatchValidationResponse(APLGLBaseModel):
    home_team_rounds: list[RoundValidationResponse]
    away_team_rounds: list[RoundValidationResponse]
    home_team_score: float = 0.0
    away_team_score: float = 0.0
    hole_results: list[MatchHoleResult] = Field(default_factory=list)
    is_valid: bool = False


class MatchInput(APLGLBaseModel):
    match_id: int
    flight_id: int
    week: int
    date_played: datetime
    rounds: list[RoundInput]


class MatchPreviewInput(APLGLBaseModel):
    """Rounds to preview for two teams, without a match (#434)."""

    home_team_id: int
    away_team_id: int
    date_played: datetime
    rounds: list[RoundInput]


class MatchPreviewRound(APLGLBaseModel):
    """A round in a match preview: the playing handicap the server computed,
    and each hole's strokes, net, maximum and validity."""

    team_id: int
    golfer_ids: list[int]
    tee_id: int
    playing_handicap: int | None = Field(
        description="None for a golfer without a handicap index: no strokes"
    )
    holes: list[HoleResultValidationResponse]
    is_valid: bool


class MatchProgress(APLGLBaseModel):
    """The match so far, from the holes every golfer has a valid score on
    (#488). The total net points are decided only at the end, so they aren't
    in the hole points; the net totals show who leads it."""

    holes_complete: list[int] = Field(
        description="Numbers of the holes every golfer has a valid score on"
    )
    home_hole_points: float
    away_hole_points: float
    home_net_total: int = Field(
        description="Home team net over the complete holes, with team strokes"
    )
    away_net_total: int


class MatchPreview(APLGLBaseModel):
    """What posting the rounds would give, without saving them (#434).

    Hole results show the team strokes on every hole even before scores are
    entered (a gross score of 0); winners and points mean something only for
    entered holes. Points and the winner are given only when every hole score
    is valid."""

    match_id: int | None = Field(description="None for a preview without a match")
    rounds: list[MatchPreviewRound]
    hole_results: list[MatchHoleResult] = Field(
        default_factory=list,
        description="Empty unless both teams have rounds with the same holes",
    )
    is_valid: bool
    home_score: float | None = None
    away_score: float | None = None
    winner: MatchHoleWinner | None = None
    winner_team_id: int | None = None
    progress: MatchProgress | None = Field(
        default=None,
        description="The match so far; None if the rounds can't be scored as a "
        "match or a golfer has no handicap index (#488)",
    )


class ScorecardGolfer(APLGLBaseModel):
    """A golfer who can play in the match, with the default tee for their
    division on the track and what they play it with."""

    golfer_id: int
    golfer_name: str
    role: str
    division_id: int | None
    division_name: str
    tee_id: int | None = Field(
        description="The division's tee on the track; None if it has none"
    )
    handicap_index: float | None = None
    playing_handicap: int | None = None
    holes: list[HolePlayingInfo] = Field(default_factory=list)


class ScorecardTeam(APLGLBaseModel):
    team_id: int
    team_name: str
    golfers: list[ScorecardGolfer]


class MatchScorecard(APLGLBaseModel):
    """What a blank match scorecard needs: both teams' golfers with their
    default tees, playing handicaps and strokes for each hole (#434)."""

    match_id: int
    flight_id: int
    week: int
    track_id: int
    date_played: datetime
    home_team: ScorecardTeam
    away_team: ScorecardTeam
