from datetime import datetime

from sqlalchemy import Column
from sqlalchemy import Enum as SAEnum
from sqlmodel import Field

from app.models.base import APLGLBaseModel, DisplayEnum
from app.models.team_golfer_link import TeamRole


class GolferAffiliation(DisplayEnum):
    APL_EMPLOYEE = "APL_EMPLOYEE"
    APL_RETIREE = "APL_RETIREE"
    APL_FAMILY = "APL_FAMILY"
    NON_APL_EMPLOYEE = "NON_APL_EMPLOYEE"


GolferAffiliation._custom_labels = {
    GolferAffiliation.APL_EMPLOYEE: "APL Employee",
    GolferAffiliation.APL_RETIREE: "APL Retiree",
    GolferAffiliation.APL_FAMILY: "APL Family",
    GolferAffiliation.NON_APL_EMPLOYEE: "Non-APL Employee",
}


class GolferBase(APLGLBaseModel):
    name: str
    affiliation: GolferAffiliation | None = Field(
        sa_column=Column(
            SAEnum(
                GolferAffiliation,
                name="golfer_affiliation_enum",
                native_enum=True,
                create_constraint=True,
            ),
            nullable=True,
        )
    )
    email: str | None = None
    phone: str | None = None
    handicap_index: float | None = None
    handicap_index_updated: datetime | None = None


class Golfer(GolferBase, table=True):
    id: int | None = Field(default=None, primary_key=True)


class GolferCreate(GolferBase):
    pass


class GolferUpdate(APLGLBaseModel):
    name: str | None = None
    affiliation: GolferAffiliation | None = None
    email: str | None = None
    phone: str | None = None
    handicap_index: float | None = None
    handicap_index_updated: datetime | None = None


class GolferRead(GolferBase):
    id: int


class GolferListItem(GolferRead):
    """A golfer in the league's golfer list, with whether they're active in
    the season asked for (#485)."""

    active: bool = False


class GolferStatisticsOLD(APLGLBaseModel):
    num_rounds: int = 0
    num_holes: int = 0
    avg_gross_score: float = 0
    avg_net_score: float = 0
    num_aces: int = 0
    num_albatrosses: int = 0
    num_eagles: int = 0
    num_birdies: int = 0
    num_pars: int = 0
    num_bogeys: int = 0
    num_double_bogeys: int = 0
    num_others: int = 0


class GolferStatisticsScoring(APLGLBaseModel):
    avg_score: float = 0
    avg_score_to_par: float = 0
    avg_par_3_score: float = 0
    avg_par_4_score: float = 0
    avg_par_5_score: float = 0
    num_aces: int = 0
    num_albatrosses: int = 0
    num_eagles: int = 0
    num_birdies: int = 0
    num_pars: int = 0
    num_bogeys: int = 0
    num_double_bogeys: int = 0
    num_others: int = 0


class GolferStatistics(APLGLBaseModel):
    golfer_id: int
    golfer_name: str
    num_rounds: int = 0
    num_holes: int = 0
    num_par_3_holes: int = 0
    num_par_4_holes: int = 0
    num_par_5_holes: int = 0
    gross_scoring: GolferStatisticsScoring = GolferStatisticsScoring()
    net_scoring: GolferStatisticsScoring = GolferStatisticsScoring()


class TeamGolferStatistics(GolferStatistics):
    golfer_team_id: int
    golfer_team_role: TeamRole


class GolferTeamData(APLGLBaseModel):
    golfer_id: int
    golfer_name: str
    golfer_role: TeamRole
    division_id: int
    division_name: str
