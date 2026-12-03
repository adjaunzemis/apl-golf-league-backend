from typing import TYPE_CHECKING, Optional

from sqlalchemy import Column
from sqlalchemy import Enum as SAEnum
from sqlmodel import Field, Relationship

from app.models.base import APLGLBaseModel, DisplayEnum
from app.models.hole import Hole, HoleRead

if TYPE_CHECKING:  # only for type checkers; avoids import cycles at runtime
    from app.models.track import Track


class TeeGender(DisplayEnum):
    MENS = "MENS"
    LADIES = "LADIES"


TeeGender._custom_labels = {  # initialize custom labels
    TeeGender.MENS: "Men's",
    TeeGender.LADIES: "Ladies'",
}


class TeeBase(APLGLBaseModel):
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
    rating: float
    slope: int
    color: str | None
    track_id: int | None = Field(default=None, foreign_key="track.id")


class Tee(TeeBase, table=True):
    id: int | None = Field(default=None, primary_key=True)
    track: Optional["Track"] = Relationship(back_populates="tees")  # noqa: UP045
    holes: list[Hole] = Relationship(back_populates="tee")

    @property
    def par(self) -> int:
        return sum(hole.par for hole in self.holes)


class TeeCreate(TeeBase):
    pass


class TeeUpdate(APLGLBaseModel):
    name: str | None = None
    gender: TeeGender | None = None
    rating: float | None = None
    slope: int | None = None
    color: str | None = None
    track_id: int | None = None


class TeeRead(TeeBase):
    id: int


class TeeReadWithHoles(TeeRead):
    holes: list[HoleRead] = None
