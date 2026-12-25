"""Read models that combine data from several aggregates.

These are API response models assembled by queries across flights, teams,
golfers, matches and handicaps. They live here, rather than in a single
aggregate's module, because placing them there would create an import cycle
(for example, `match` already imports `flight` and `team`, and `handicap`
already imports `golfer`).

Note: `GolferTeamData` here is the API read model for a golfer's team history;
it is unrelated to the smaller `app.models.golfer.GolferTeamData`.
"""

from sqlmodel import Field

from app.models.base import APLGLBaseModel
from app.models.division import DivisionData
from app.models.golfer import GolferAffiliation, GolferStatisticsOLD
from app.models.handicap import HandicapIndexData
from app.models.match import MatchData, MatchSummary
from app.models.round import RoundResults
from app.models.team import TeamRead


class GolferTeamData(APLGLBaseModel):
    team_id: int
    golfer_id: int
    golfer_name: str
    golfer_email: str | None = None
    division_id: int | None = None
    division_name: str
    flight_id: int | None = None
    flight_name: str | None = None
    tournament_id: int | None = None
    tournament_name: str | None = None
    team_name: str
    role: str
    year: int
    statistics: GolferStatisticsOLD | None = None
    handicap_index: float | None = None
    handicap_index_updated: str | None = None


class GolferData(APLGLBaseModel):
    golfer_id: int
    name: str
    affiliation: GolferAffiliation | None = None
    email: str | None = None
    phone: str | None = None
    member_since: int | None = None
    handicap_index_data: HandicapIndexData | None = None


class GolferDataWithCount(APLGLBaseModel):
    num_golfers: int
    golfers: list[GolferData]


class FlightTeamWithMatchData(APLGLBaseModel):
    id: int
    name: str
    year: int
    flight_id: int
    golfers: list[GolferTeamData] = Field(default_factory=list)
    matches: list[MatchData] = Field(default_factory=list)


class FlightTeamReadWithGolfers(TeamRead):
    flight_id: int
    seed: int | None = None
    golfers: list[GolferTeamData]


class TournamentTeamData(TeamRead):
    id: int
    name: str
    year: int
    tournament_id: int
    golfers: list[GolferTeamData]
    rounds: list[RoundResults] | None = Field(default_factory=list)


class FlightData(APLGLBaseModel):
    id: int
    year: int
    name: str
    course_id: int | None = None
    course: str | None = None
    logo_url: str | None = None
    secretary: str | None = None
    secretary_email: str | None = None
    secretary_phone: str | None = None
    signup_start_date: str | None = None
    signup_stop_date: str | None = None
    start_date: str | None = None
    weeks: int | None = None
    tee_times: str | None = None
    locked: bool = False
    is_playoff: bool = False
    divisions: list[DivisionData] = Field(default_factory=list)
    teams: list[FlightTeamReadWithGolfers] = Field(default_factory=list)
    matches: list[MatchSummary] = Field(default_factory=list)


class TournamentData(APLGLBaseModel):
    id: int
    year: int
    name: str
    date: str | None = None
    course_id: int | None = None
    course: str | None = None
    logo_url: str | None = None
    secretary: str | None = None
    secretary_email: str | None = None
    secretary_phone: str | None = None
    signup_start_date: str | None = None
    signup_stop_date: str | None = None
    members_entry_fee: float | None = None
    non_members_entry_fee: float | None = None
    locked: bool = False
    divisions: list[DivisionData] = Field(default_factory=list)
    teams: list[TournamentTeamData] = Field(default_factory=list)
    shotgun: bool = False
    strokeplay: bool = False
    bestball: int = 0
    scramble: bool = False
    shamble: bool = False
    ryder_cup: bool = False
    individual: bool = False
    chachacha: bool = False
