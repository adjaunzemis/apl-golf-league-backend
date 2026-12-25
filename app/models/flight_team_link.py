from sqlalchemy import CheckConstraint, UniqueConstraint
from sqlmodel import Field

from app.models.base import APLGLBaseModel


class FlightTeamLink(APLGLBaseModel, table=True):
    """A team's place in a flight, with its seed in a playoff flight (#486)."""

    __table_args__ = (
        UniqueConstraint("flight_id", "seed", name="flightteamlink_flight_id_seed_key"),
        CheckConstraint("seed >= 1", name="flightteamlink_seed_check"),
    )

    flight_id: int = Field(default=None, foreign_key="flight.id", primary_key=True)
    team_id: int = Field(default=None, foreign_key="team.id", primary_key=True)
    seed: int | None = None
