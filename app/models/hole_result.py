from typing import TYPE_CHECKING, Optional

from sqlmodel import Field, Relationship

from app.models.base import APLGLBaseModel
from app.models.hole import Hole, HoleRead

if TYPE_CHECKING:  # only for type checkers; avoids import cycles at runtime
    from app.models.round import Round


class HoleResultBase(APLGLBaseModel):
    round_id: int = Field(foreign_key="round.id")
    hole_id: int = Field(foreign_key="hole.id")
    handicap_strokes: int
    gross_score: int
    adjusted_gross_score: int
    net_score: int


class HoleResult(HoleResultBase, table=True):
    id: int | None = Field(default=None, primary_key=True)
    round: Optional["Round"] = Relationship(back_populates="hole_results")  # noqa: UP045
    hole: Hole = Relationship()


class HoleResultCreate(HoleResultBase):
    pass


class HoleResultUpdate(APLGLBaseModel):
    round_id: int | None = None
    hole_id: int | None = None
    handicap_strokes: int | None = None
    gross_score: int | None = None
    adjusted_gross_score: int | None = None
    net_score: int | None = None


class HoleResultRead(HoleResultBase):
    id: int


class HoleResultReadWithHole(HoleResultRead):
    hole: HoleRead | None = None


# TODO: Remove this custom data class, consolidate with HoleResultRead*
class HoleResultData(APLGLBaseModel):
    hole_result_id: int
    round_id: int
    hole_id: int
    number: int
    par: int
    yardage: int = None
    stroke_index: int = None
    handicap_strokes: int = None
    gross_score: int
    adjusted_gross_score: int = None
    net_score: int = None


class HoleResultValidationRequest(APLGLBaseModel):
    number: int
    par: int
    stroke_index: int
    gross_score: int


class HoleResultValidationResponse(HoleResultValidationRequest):
    handicap_strokes: int
    adjusted_gross_score: int
    net_score: int
    max_gross_score: int
    is_valid: bool = False


class HoleResultSubmissionResponse(HoleResultValidationResponse):
    hole_result_id: int
    hole_id: int
