from typing import TYPE_CHECKING, List, Optional

from sqlmodel import Field, Relationship

from app.models.base import APLGLBaseModel
from app.models.flight_team_link import FlightTeamLink
from app.models.golfer import Golfer
from app.models.team_golfer_link import TeamGolferLink
from app.models.tournament_team_link import TournamentTeamLink

if TYPE_CHECKING:  # only for type checkers; avoids import cycles at runtime
    from app.models.flight import Flight
    from app.models.tournament import Tournament


class TeamBase(APLGLBaseModel):
    name: str


class Team(TeamBase, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    flight: Optional["Flight"] = Relationship(
        link_model=FlightTeamLink, sa_relationship_kwargs={"viewonly": True}
    )
    tournament: Optional["Tournament"] = Relationship(
        link_model=TournamentTeamLink, sa_relationship_kwargs={"viewonly": True}
    )
    golfers: List[Golfer] = Relationship(link_model=TeamGolferLink)


class TeamCreate(TeamBase):
    pass


class TeamUpdate(APLGLBaseModel):
    name: Optional[str] = None


class TeamRead(TeamBase):
    id: int
