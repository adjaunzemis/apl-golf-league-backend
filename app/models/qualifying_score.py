from datetime import datetime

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
