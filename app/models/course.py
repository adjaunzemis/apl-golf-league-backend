from sqlmodel import Field, Relationship

from app.models.base import APLGLBaseModel
from app.models.tee import TeeGender
from app.models.track import Track, TrackReadWithTees


class CourseBase(APLGLBaseModel):
    name: str
    year: int
    address: str | None
    phone: str | None
    website: str | None


class Course(CourseBase, table=True):
    id: int | None = Field(default=None, primary_key=True)
    tracks: list[Track] = Relationship(back_populates="course")


class CourseCreate(CourseBase):
    pass


class CourseUpdate(APLGLBaseModel):
    name: str | None = None
    year: int | None = None
    address: str | None = None
    phone: str | None = None
    website: str | None = None


class CourseRead(CourseBase):
    id: int


class CourseReadWithTracks(CourseRead):
    tracks: list[TrackReadWithTees] = None


# Input schemas for creating or updating a course with its tracks, tees and holes


class HoleData(APLGLBaseModel):
    id: int | None = None
    number: int
    par: int
    yardage: int | None = None
    stroke_index: int


class TeeData(APLGLBaseModel):
    id: int | None = None
    name: str
    gender: TeeGender
    rating: float
    slope: int
    color: str | None = None
    holes: list[HoleData] = []


class TrackData(APLGLBaseModel):
    id: int | None = None
    name: str
    tees: list[TeeData] = []


class CourseData(APLGLBaseModel):
    id: int | None = None
    name: str
    year: int
    address: str | None = None
    phone: str | None = None
    website: str | None = None
    tracks: list[TrackData] = []
