from typing import TYPE_CHECKING, Optional

from sqlmodel import Field, Relationship

from app.models.base import APLGLBaseModel
from app.models.flight_team_link import FlightTeamLink
from app.models.golfer import Golfer
from app.models.team_golfer_link import TeamGolferLink, TeamRole
from app.models.tournament_team_link import TournamentTeamLink

if TYPE_CHECKING:  # only for type checkers; avoids import cycles at runtime
    from app.models.flight import Flight
    from app.models.tournament import Tournament


class TeamBase(APLGLBaseModel):
    name: str


class Team(TeamBase, table=True):
    id: int | None = Field(default=None, primary_key=True)
    flight: Optional["Flight"] = Relationship(  # noqa: UP045
        link_model=FlightTeamLink, sa_relationship_kwargs={"viewonly": True}
    )
    tournament: Optional["Tournament"] = Relationship(  # noqa: UP045
        link_model=TournamentTeamLink, sa_relationship_kwargs={"viewonly": True}
    )
    golfers: list[Golfer] = Relationship(link_model=TeamGolferLink)


class TeamCreate(TeamBase):
    pass


class TeamUpdate(APLGLBaseModel):
    name: str | None = None


class TeamRead(TeamBase):
    id: int


class TeamGolferSignupData(APLGLBaseModel):
    golfer_id: int
    golfer_name: str
    role: TeamRole
    division_id: int


class TeamSignupData(APLGLBaseModel):
    flight_id: int | None = None
    tournament_id: int | None = None
    name: str
    golfer_data: list[TeamGolferSignupData]
