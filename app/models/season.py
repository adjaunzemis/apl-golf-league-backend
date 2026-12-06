from sqlmodel import Field

from app.models.base import APLGLBaseModel


class Season(APLGLBaseModel, table=True):
    year: int = Field(..., description="Year for this season", primary_key=True)
    is_active: bool = Field(False, description="True if this is the active season")


class SeasonRead(APLGLBaseModel):
    year: int
    is_active: bool


class SeasonCreate(APLGLBaseModel):
    year: int = Field(..., description="Year for this season")


class GolferSeasonStatistics(APLGLBaseModel):
    golfer_id: int
    name: str
    starting_handicap_index: float
    current_handicap_index: float
    rounds_played: int
    avg_gross_to_par: float
    avg_gross_differential: float
    avg_net_to_par: float
    avg_net_differential: float
