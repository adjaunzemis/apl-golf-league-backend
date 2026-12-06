from sqlmodel import Field, Relationship

from app.models.base import APLGLBaseModel
from app.models.division import Division
from app.models.flight import Flight
from app.models.golfer import Golfer


class SubstituteBase(APLGLBaseModel):
    golfer_id: int = Field(foreign_key="golfer.id", primary_key=True)
    flight_id: int = Field(foreign_key="flight.id", primary_key=True)
    division_id: int = Field(foreign_key="division.id")


class Substitute(SubstituteBase, table=True):
    golfer: Golfer = Relationship()
    flight: Flight = Relationship()
    division: Division = Relationship()


class SubstituteCreate(SubstituteBase):
    pass


class SubstituteRead(SubstituteBase):
    pass
