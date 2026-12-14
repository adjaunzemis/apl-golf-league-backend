from datetime import date, datetime

from sqlalchemy import Column
from sqlalchemy import Enum as SAEnum
from sqlmodel import Field, Relationship

from app.models.base import APLGLBaseModel, DisplayEnum
from app.models.golfer import Golfer
from app.models.tee import TeeGender


class QualifyingScoreType(DisplayEnum):
    QUALIFYING_ROUND = "QUALIFYING_ROUND"
    OFFICIAL_HANDICAP_INDEX = "OFFICIAL_HANDICAP_INDEX"


class QualifyingScoreBase(APLGLBaseModel):
    golfer_id: int = Field(default=None, foreign_key="golfer.id")
    year: int
    type: QualifyingScoreType = Field(
        sa_column=Column(
            SAEnum(
                QualifyingScoreType,
                name="qualifying_score_type_enum",
                native_enum=True,
                create_constraint=True,
            ),
            nullable=False,
        )
    )
    score_differential: float
    date_updated: datetime
    date_played: datetime | None = None
    course_name: str | None = None
    track_name: str | None = None
    tee_name: str | None = None
    tee_gender: TeeGender | None = Field(
        default=None,
        sa_column=Column(
            SAEnum(
                TeeGender,
                name="tee_gender_enum",
                native_enum=True,
                create_constraint=True,
            ),
            nullable=True,
        ),
    )
    tee_par: int | None = None
    tee_rating: float | None = None
    tee_slope: float | None = None
    gross_score: int | None = None
    adjusted_gross_score: int | None = None
    comment: str | None = None


class QualifyingScore(QualifyingScoreBase, table=True):
    id: int | None = Field(default=None, primary_key=True)
    golfer: Golfer = Relationship()


class QualifyingScoreCreate(QualifyingScoreBase):
    pass


class QualifyingScoreUpdate(APLGLBaseModel):
    golfer_id: int | None = None
    year: int | None = None
    type: QualifyingScoreType | None = None
    score_differential: float | None = None
    date_updated: datetime | None = None
    date_played: datetime | None = None
    course_name: str | None = None
    track_name: str | None = None
    tee_name: str | None = None
    tee_gender: TeeGender | None = None
    tee_par: int | None = None
    tee_rating: float | None = None
    tee_slope: float | None = None
    gross_score: int | None = None
    adjusted_gross_score: int | None = None
    comment: str | None = None


class QualifyingScoreRead(QualifyingScoreBase):
    id: int


# --- Computed on the server (#437) ------------------------------------------------


class QualifyingHoleInput(APLGLBaseModel):
    par: int = Field(ge=3, le=6)
    gross_score: int = Field(ge=1)


class QualifyingRoundInput(APLGLBaseModel):
    """A qualifying round as played: the server adjusts the scores and computes
    the differential, the year and the stored date."""

    golfer_id: int
    date_played: date = Field(description="The day played (Eastern time)")
    course_name: str = Field(min_length=1)
    track_name: str = Field(min_length=1)
    tee_name: str = Field(min_length=1)
    tee_gender: TeeGender
    tee_rating: float = Field(gt=0, description="For the holes played")
    tee_slope: int = Field(ge=55, le=155)
    holes: list[QualifyingHoleInput] = Field(min_length=9, max_length=9)
    comment: str | None = None


class QualifyingHolePreview(APLGLBaseModel):
    number: int
    par: int
    gross_score: int
    adjusted_gross_score: int
    max_score: int


class QualifyingRoundPreview(APLGLBaseModel):
    """What posting a qualifying round would store, without saving it."""

    golfer_id: int
    year: int
    date_played: datetime
    tee_par: int
    gross_score: int
    adjusted_gross_score: int
    score_differential: float
    holes: list[QualifyingHolePreview]


class OfficialHandicapIndexInput(APLGLBaseModel):
    """An official handicap index, stored as two qualifying scores of half the
    index each."""

    golfer_id: int
    handicap_index: float = Field(ge=-10, le=54)
    date_played: date = Field(description="The day the index applies (Eastern time)")
    comment: str | None = None
