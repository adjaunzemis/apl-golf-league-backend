"""mark playoff flights, and store playoff seeds

Revision ID: e598e257cf77
Revises: 2521443c1462
Create Date: 2026-12-25

flight.is_playoff replaces finding a playoff flight by its name (#486). The
upgrade sets it on every flight with "playoff" in its name, in any case.
flightteamlink.seed is a team's seed in a playoff flight: at least 1, unique
within a flight, and NULL for every existing link.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e598e257cf77"
down_revision: Union[str, Sequence[str], None] = "2521443c1462"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "flight",
        sa.Column(
            "is_playoff", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )
    op.execute("UPDATE flight SET is_playoff = TRUE WHERE name ILIKE '%playoff%'")
    op.alter_column("flight", "is_playoff", server_default=None)

    op.add_column("flightteamlink", sa.Column("seed", sa.Integer(), nullable=True))
    op.create_check_constraint(
        "flightteamlink_seed_check", "flightteamlink", "seed >= 1"
    )
    op.create_unique_constraint(
        "flightteamlink_flight_id_seed_key", "flightteamlink", ["flight_id", "seed"]
    )


def downgrade() -> None:
    op.drop_constraint(
        "flightteamlink_flight_id_seed_key", "flightteamlink", type_="unique"
    )
    op.drop_constraint("flightteamlink_seed_check", "flightteamlink", type_="check")
    op.drop_column("flightteamlink", "seed")
    op.drop_column("flight", "is_playoff")
