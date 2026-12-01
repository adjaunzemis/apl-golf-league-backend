from typing import List, Optional

from sqlmodel import Field, Relationship

from app.models.base import APLGLBaseModel
from app.models.tee import TeeGender
from app.models.track import Track, TrackReadWithTees


class CourseBase(APLGLBaseModel):
    name: str
    year: int
    address: Optional[str]
    phone: Optional[str]
    website: Optional[str]


class Course(CourseBase, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    tracks: List[Track] = Relationship(back_populates="course")


class CourseCreate(CourseBase):
    pass


class CourseUpdate(APLGLBaseModel):
    name: Optional[str] = None
    year: Optional[int] = None
    address: Optional[str] = None
    phone: Optional[str] = None
    website: Optional[str] = None


class CourseRead(CourseBase):
    id: int


class CourseReadWithTracks(CourseRead):
    tracks: List[TrackReadWithTees] = None


# Input schemas for creating or updating a course with its tracks, tees and holes


class HoleData(APLGLBaseModel):
    id: Optional[int] = None
    number: int
    par: int
    yardage: Optional[int] = None
    stroke_index: int


class TeeData(APLGLBaseModel):
    id: Optional[int] = None
    name: str
    gender: TeeGender
    rating: float
    slope: int
    color: Optional[str] = None
    holes: List[HoleData] = []


class TrackData(APLGLBaseModel):
    id: Optional[int] = None
    name: str
    tees: List[TeeData] = []


class CourseData(APLGLBaseModel):
    id: Optional[int] = None
    name: str
    year: int
    address: Optional[str] = None
    phone: Optional[str] = None
    website: Optional[str] = None
    tracks: List[TrackData] = []
