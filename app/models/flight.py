from datetime import datetime

from sqlalchemy import Column
from sqlalchemy import Enum as SAEnum
from sqlmodel import Field, Relationship

from app.models.base import APLGLBaseModel, DisplayEnum
from app.models.course import Course
from app.models.division import Division, DivisionCreate
from app.models.flight_division_link import FlightDivisionLink
from app.models.flight_team_link import FlightTeamLink
from app.models.golfer import Golfer, TeamGolferStatistics
from app.models.team import Team
from app.models.team_golfer_link import TeamRole


class FlightBase(APLGLBaseModel):
    name: str
    year: int
    course_id: int | None = Field(default=None, foreign_key="course.id")
    logo_url: str | None = None
    secretary: str
    secretary_email: str | None = None
    secretary_phone: str | None = None
    signup_start_date: datetime
    signup_stop_date: datetime
    start_date: datetime
    weeks: int
    tee_times: str | None = None
    locked: bool = False


class Flight(FlightBase, table=True):
    id: int | None = Field(default=None, primary_key=True)
    course: Course = Relationship()
    divisions: list[Division] | None = Relationship(link_model=FlightDivisionLink)
    teams: list[Team] | None = Relationship(link_model=FlightTeamLink)


class FlightCreate(FlightBase):
    id: int | None = None
    divisions: list[DivisionCreate] = None


class FlightUpdate(APLGLBaseModel):
    name: str | None = None
    year: int | None = None
    course_id: int | None = None
    logo_url: str | None = None
    secretary: str | None = None
    secretary_email: str | None = None
    secretary_phone: str | None = None
    signup_start_date: datetime | None = None
    signup_stop_date: datetime | None = None
    start_date: datetime | None = None
    weeks: int | None = None
    tee_times: str | None = None
    locked: bool | None = None


class FlightRead(FlightBase):
    id: int


class FlightInfo(APLGLBaseModel):
    id: int
    year: int
    name: str
    course: str | None = None
    address: str | None = None
    phone: str | None = None
    logo_url: str | None = None
    secretary: str
    secretary_email: str | None = None
    signup_start_date: str
    signup_stop_date: str
    start_date: str
    weeks: int
    tee_times: str | None = None
    num_teams: int


class FlightGolfer(APLGLBaseModel):
    golfer_id: int
    name: str
    role: TeamRole
    division: str
    handicap_index: float | None
    email: str | None


class FlightTeam(APLGLBaseModel):
    flight_id: int
    team_id: int
    name: str
    golfers: list[FlightGolfer] = Field(default_factory=list)


class FlightStandingsTeam(APLGLBaseModel):
    team_id: int
    team_name: str
    points_won: float = 0
    matches_played: int = 0
    avg_points: float = 0
    position: str = ""


class FlightStandings(APLGLBaseModel):
    flight_id: int
    teams: list[FlightStandingsTeam]


class FlightGolferStatistics(TeamGolferStatistics):
    num_matches: int = 0
    points_won: float = 0
    avg_points_won: float = 0


class FlightStatistics(APLGLBaseModel):
    flight_id: int
    golfers: list[FlightGolferStatistics] = Field(default_factory=list)


class FlightHighlightType(DisplayEnum):
    """In order of importance, which sorts highlights within a week."""

    HOLE_IN_ONE = "HOLE_IN_ONE"
    ALBATROSS = "ALBATROSS"
    EAGLE = "EAGLE"
    LOW_GROSS = "LOW_GROSS"
    LOW_NET = "LOW_NET"
    WIN_STREAK = "WIN_STREAK"


class FlightHighlight(APLGLBaseModel):
    """Something worth a mention, about a golfer or (for streaks) a team. The
    frontend writes the wording."""

    type: FlightHighlightType
    week: int
    date_played: datetime | None = None
    team_id: int
    team_name: str
    golfer_id: int | None = None
    golfer_name: str | None = None
    match_id: int
    round_id: int | None = None
    hole_number: int | None = None
    par: int | None = None
    # Strokes on the hole or for the round, or the number of wins in a streak
    value: int


class FlightHighlights(APLGLBaseModel):
    flight_id: int
    highlights: list[FlightHighlight] = Field(default_factory=list)


class FlightFreeAgentCadence(DisplayEnum):
    WEEKLY = "WEEKLY"
    BIWEEKLY = "BIWEEKLY"
    MONTHLY = "MONTHLY"
    OCCASIONALLY = "OCCASIONALLY"


class FlightFreeAgentBase(APLGLBaseModel):
    golfer_id: int = Field(foreign_key="golfer.id", primary_key=True)
    flight_id: int = Field(foreign_key="flight.id", primary_key=True)
    division_id: int = Field(foreign_key="division.id")
    cadence: FlightFreeAgentCadence = Field(
        sa_column=Column(
            SAEnum(
                FlightFreeAgentCadence,
                name="flight_free_agent_cadence_enum",
                native_enum=True,
                create_constraint=True,
            ),
            nullable=False,
        )
    )


class FlightFreeAgent(FlightFreeAgentBase, table=True):
    golfer: Golfer = Relationship()
    flight: Flight = Relationship()
    division: Division = Relationship()


class FlightFreeAgentCreate(FlightFreeAgentBase):
    pass


class FlightFreeAgentRead(FlightFreeAgentBase):
    pass


class FlightFreeAgentGolfer(FlightGolfer):
    cadence: FlightFreeAgentCadence
