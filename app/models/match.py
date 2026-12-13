from datetime import datetime

from sqlmodel import Field, Relationship

from app.models.base import APLGLBaseModel, DisplayEnum
from app.models.flight import Flight, FlightRead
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
    # Ignored: the server computes the match points (#434). Remove once clients
    # stop sending them (#438)
    home_score: float | None = None
    away_score: float | None = None
    rounds: list[RoundInput]
