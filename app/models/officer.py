from sqlalchemy import Column
from sqlalchemy import Enum as SAEnum
from sqlmodel import Field

from app.models.base import APLGLBaseModel, DisplayEnum


class Committee(DisplayEnum):
    LEAGUE = "LEAGUE"
    EXECUTIVE = "EXECUTIVE"
    RULES = "RULES"
    TOURNAMENT = "TOURNAMENT"
    BANQUET_AND_AWARDS = "BANQUET_AND_AWARDS"
    PUBLICITY = "PUBLICITY"
    PLANNING = "PLANNING"


class OfficerBase(APLGLBaseModel):
    name: str
    year: int
    committee: Committee = Field(
        sa_column=Column(
            SAEnum(
                Committee,
                name="committee_enum",
                native_enum=True,
                create_constraint=True,
            ),
            nullable=False,
        )
    )
    role: str
    email: str | None
    phone: str | None


class Officer(OfficerBase, table=True):
    id: int | None = Field(default=None, primary_key=True)


class OfficerCreate(OfficerBase):
    pass


class OfficerUpdate(APLGLBaseModel):
    name: str | None = None
    year: int | None = None
    committee: Committee | None = None
    role: str | None = None
    email: str | None = None
    phone: str | None = None


class OfficerRead(OfficerBase):
    id: int
