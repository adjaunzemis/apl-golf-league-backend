from typing import TYPE_CHECKING, Optional

from sqlmodel import Field, Relationship

from app.models.base import APLGLBaseModel

if TYPE_CHECKING:  # only for type checkers; avoids import cycles at runtime
    from app.models.tee import Tee


class HoleBase(APLGLBaseModel):
    number: int
    par: int
    yardage: int | None = None
    stroke_index: int
    tee_id: int | None = Field(default=None, foreign_key="tee.id")


class Hole(HoleBase, table=True):
    id: int | None = Field(default=None, primary_key=True)
    tee: Optional["Tee"] = Relationship(back_populates="holes")  # noqa: UP045


class HoleCreate(HoleBase):
    pass


class HoleUpdate(APLGLBaseModel):
    number: int | None = None
    par: int | None = None
    yardage: int | None = None
    stroke_index: int | None = None
    tee_id: int | None = None


class HoleRead(HoleBase):
    id: int
