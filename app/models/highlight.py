"""Highlights: notable moments shown on the league's pages (#479).

A highlight is stored, not worked out on each request, so officers can write
their own and hide automatic ones. It can belong to several things at once: an
eagle is the golfer's, their team's, the flight's and the season's. Each page
lists the highlights that point at it (`flight_id = X`, `golfer_id = X`, ...).
One that points at nothing but its season is league-wide.

Automatic highlights (eagles, low rounds, streaks) are added and updated when
scores are posted or corrected; their wording is the frontend's, from `kind`
and `details`. Manual ones (kudos) carry an officer's `message`.
"""

from datetime import date, datetime
from typing import Any

from pydantic import field_validator
from sqlalchemy import JSON, Column, DateTime, Index
from sqlalchemy import Enum as SAEnum
from sqlmodel import Field

from app.models.base import APLGLBaseModel, DisplayEnum

MESSAGE_MAX_LENGTH = 500


class HighlightKind(DisplayEnum):
    HOLE_IN_ONE = "HOLE_IN_ONE"
    ALBATROSS = "ALBATROSS"
    EAGLE = "EAGLE"
    LOW_GROSS_ROUND = "LOW_GROSS_ROUND"
    LOW_NET_ROUND = "LOW_NET_ROUND"
    WIN_STREAK = "WIN_STREAK"
    UPSET = "UPSET"
    CLOSE_WIN = "CLOSE_WIN"
    KUDOS = "KUDOS"


HighlightKind._custom_labels = {HighlightKind.HOLE_IN_ONE: "Hole in One"}


class HighlightSource(DisplayEnum):
    AUTO = "AUTO"
    MANUAL = "MANUAL"


def _reference(table: str, description: str) -> Any:
    """A nullable link to another record; deleting that record deletes the
    highlight, since a highlight about a deleted round means nothing."""
    return Field(
        default=None,
        foreign_key=f"{table}.id",
        ondelete="CASCADE",
        nullable=True,
        description=description,
    )


class HighlightScope(APLGLBaseModel):
    """What a highlight is about, and so which pages show it."""

    year: int = Field(foreign_key="season.year", description="Season it belongs to")
    golfer_id: int | None = _reference("golfer", "Golfer it's about")
    team_id: int | None = _reference("team", "Team it's about")
    flight_id: int | None = _reference("flight", "Flight it happened in")
    tournament_id: int | None = _reference("tournament", "Tournament it happened in")
    match_id: int | None = _reference("match", "Match it happened in")
    round_id: int | None = _reference("round", "Round it happened in")
    week: int | None = Field(default=None, description="Flight week, if any")


class Highlight(HighlightScope, table=True):
    __table_args__ = (
        Index("ix_highlight_year_occurred_on", "year", "occurred_on"),
        Index("ix_highlight_golfer_id", "golfer_id"),
        Index("ix_highlight_team_id", "team_id"),
        Index("ix_highlight_flight_id", "flight_id"),
        Index("ix_highlight_tournament_id", "tournament_id"),
        Index("ix_highlight_match_id", "match_id"),
        Index("ix_highlight_round_id", "round_id"),
    )

    id: int | None = Field(default=None, primary_key=True)
    kind: HighlightKind = Field(
        sa_column=Column(
            SAEnum(
                HighlightKind,
                name="highlight_kind_enum",
                native_enum=True,
                create_constraint=True,
            ),
            nullable=False,
        )
    )
    source: HighlightSource = Field(
        sa_column=Column(
            SAEnum(
                HighlightSource,
                name="highlight_source_enum",
                native_enum=True,
                create_constraint=True,
            ),
            nullable=False,
        )
    )
    occurred_on: date
    details: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    message: str | None = None
    hidden: bool = False
    dedupe_key: str | None = Field(
        default=None,
        unique=True,
        description="Identifies an automatic highlight, so recalculating updates it",
    )
    created_by_user_id: int | None = Field(
        default=None, foreign_key="user.id", ondelete="SET NULL", nullable=True
    )
    created_at: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False)
    )
    updated_at: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False)
    )


class HighlightCreate(HighlightScope):
    """An officer's own highlight (kudos). Automatic ones are never created here."""

    message: str = Field(max_length=MESSAGE_MAX_LENGTH)
    occurred_on: date | None = Field(default=None, description="Defaults to today")

    @field_validator("message")
    @classmethod
    def message_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Write a message for the highlight")
        return value


class HighlightUpdate(APLGLBaseModel):
    message: str | None = Field(default=None, max_length=MESSAGE_MAX_LENGTH)
    hidden: bool | None = None

    @field_validator("message")
    @classmethod
    def message_not_blank(cls, value: str | None) -> str | None:
        if value is None:
            return value
        value = value.strip()
        if not value:
            raise ValueError("Write a message for the highlight")
        return value


class HighlightRead(HighlightScope):
    id: int
    kind: HighlightKind
    source: HighlightSource
    occurred_on: date
    details: dict[str, Any]
    message: str | None
    hidden: bool
    created_at: datetime
    golfer_name: str | None = None
    team_name: str | None = None
    flight_name: str | None = None
    tournament_name: str | None = None


class HoleFacts(APLGLBaseModel):
    number: int
    par: int
    gross_score: int


class RoundFacts(APLGLBaseModel):
    """A posted round, as the highlight rules see it."""

    round_id: int
    played_on: date
    golfer_id: int | None = Field(description="None for a group (scramble) round")
    team_id: int | None
    match_id: int | None = None
    week: int | None = None
    gross_score: int
    net_score: int
    par: int
    holes: list[HoleFacts]


class MatchFacts(APLGLBaseModel):
    """A flight match, as the highlight rules see it."""

    match_id: int
    week: int
    home_team_id: int
    away_team_id: int
    home_score: float | None
    away_score: float | None
    has_rounds: bool
    played_on: date | None = Field(description="Its rounds' date, if posted")
    home_team_name: str = ""
    away_team_name: str = ""
    home_seed: int | None = Field(default=None, description="In a playoff flight")
    away_seed: int | None = None


class PlannedHighlight(HighlightScope):
    """An automatic highlight the rules say should exist."""

    kind: HighlightKind
    occurred_on: date
    details: dict[str, Any]
    dedupe_key: str


class HighlightRefresh(APLGLBaseModel):
    """What recalculating a scope's automatic highlights changed."""

    created: int = 0
    updated: int = 0
    deleted: int = 0

    def add(self, other: "HighlightRefresh") -> "HighlightRefresh":
        return HighlightRefresh(
            created=self.created + other.created,
            updated=self.updated + other.updated,
            deleted=self.deleted + other.deleted,
        )


class HighlightRegenerateReport(HighlightRefresh):
    """A season's automatic highlights, recalculated."""

    year: int
    flights: int = 0
    tournaments: int = 0
