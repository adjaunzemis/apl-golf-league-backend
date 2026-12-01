from typing import TYPE_CHECKING, List, Optional

from sqlmodel import Field, Relationship

from app.models.base import APLGLBaseModel
from app.models.tee import Tee, TeeReadWithHoles

if TYPE_CHECKING:  # only for type checkers; avoids import cycles at runtime
    from app.models.course import Course


class TrackBase(APLGLBaseModel):
    name: str
    course_id: Optional[int] = Field(default=None, foreign_key="course.id")


class Track(TrackBase, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    course: Optional["Course"] = Relationship(back_populates="tracks")
    tees: List[Tee] = Relationship(back_populates="track")


class TrackCreate(TrackBase):
    pass


class TrackUpdate(APLGLBaseModel):
    name: Optional[str] = None
    course_id: Optional[int] = None


class TrackRead(TrackBase):
    id: int


class TrackReadWithTees(TrackRead):
    tees: List[TeeReadWithHoles] = None
