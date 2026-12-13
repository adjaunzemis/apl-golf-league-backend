from typing import TYPE_CHECKING, Optional

from sqlalchemy import Column
from sqlalchemy import Enum as SAEnum
from sqlmodel import Field, Relationship

from app.models.base import APLGLBaseModel
from app.models.flight_division_link import FlightDivisionLink
from app.models.tee import TeeGender
from app.models.tournament_division_link import TournamentDivisionLink

if TYPE_CHECKING:  # only for type checkers; avoids import cycles at runtime
    from app.models.flight import Flight
    from app.models.tournament import Tournament


class DivisionBase(APLGLBaseModel):
    name: str
    gender: TeeGender = Field(
        sa_column=Column(
            SAEnum(
                TeeGender,
                name="tee_gender_enum",
                native_enum=True,
                create_constraint=True,
            ),
            nullable=False,
        )
    )
    primary_tee_id: int | None = Field(default=None, foreign_key="tee.id")
    secondary_tee_id: int | None = Field(default=None, foreign_key="tee.id")


class Division(DivisionBase, table=True):
    id: int | None = Field(default=None, primary_key=True)
    flight: Optional["Flight"] = Relationship(  # noqa: UP045
        link_model=FlightDivisionLink, sa_relationship_kwargs={"viewonly": True}
    )
    tournament: Optional["Tournament"] = Relationship(  # noqa: UP045
        link_model=TournamentDivisionLink, sa_relationship_kwargs={"viewonly": True}
    )


class DivisionCreate(DivisionBase):
    id: int | None = None
    pass


class DivisionUpdate(APLGLBaseModel):
    name: str | None = None
    gender: TeeGender | None = None
    primary_tee_id: int | None = None
    secondary_tee_id: int | None = None


class DivisionRead(DivisionBase):
    id: int


class DivisionData(APLGLBaseModel):
    id: int
    flight_id: int = None
    tournament_id: int = None
    name: str
    gender: TeeGender
    primary_track_id: int
    primary_track_name: str
    primary_tee_id: int
    primary_tee_name: str
    primary_tee_par: int
    primary_tee_rating: float
    primary_tee_slope: int
    secondary_track_id: int
    secondary_track_name: str
    secondary_tee_id: int
    secondary_tee_par: int
    secondary_tee_name: str
    secondary_tee_rating: float
    secondary_tee_slope: int


class FlightDivision(APLGLBaseModel):
    id: int
    flight_id: int
    name: str
    gender: TeeGender
    primary_track_id: int
    primary_track_name: str
    primary_tee_id: int
    primary_tee_name: str
    primary_tee_par: int
    primary_tee_rating: float
    primary_tee_slope: int
    secondary_track_id: int
    secondary_track_name: str
    secondary_tee_id: int
    secondary_tee_par: int
    secondary_tee_name: str
    secondary_tee_rating: float
    secondary_tee_slope: int


class TournamentDivision(APLGLBaseModel):
    id: int
    tournament_id: int
    name: str
    gender: TeeGender
    primary_track_id: int
    primary_track_name: str
    primary_tee_id: int
    primary_tee_name: str
    primary_tee_par: int
    primary_tee_rating: float
    primary_tee_slope: int
    secondary_track_id: int
    secondary_track_name: str
    secondary_tee_id: int
    secondary_tee_par: int
    secondary_tee_name: str
    secondary_tee_rating: float
    secondary_tee_slope: int
