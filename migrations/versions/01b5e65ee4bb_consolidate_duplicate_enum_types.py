"""store TeeGender and LeagueDuesType in one enum type each

Revision ID: 01b5e65ee4bb
Revises: 3c9e1d5a7b24
Create Date: 2026-12-12

teegender and leagueduestype have the same labels as tee_gender_enum and
league_dues_type_enum. Move their columns to the *_enum types and drop them
(#429). The labels match, so every stored value converts.
"""

from typing import Sequence, Union

from alembic import op

revision: str = "01b5e65ee4bb"
down_revision: Union[str, Sequence[str], None] = "3c9e1d5a7b24"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# duplicate type: (type it merges into, labels)
DUPLICATES = {
    "teegender": ("tee_gender_enum", ["MENS", "LADIES"]),
    "leagueduestype": (
        "league_dues_type_enum",
        ["FLIGHT_DUES", "TOURNAMENT_ONLY_DUES"],
    ),
}

# (table, column, duplicate type)
COLUMNS = [
    ("division", "gender", "teegender"),
    ("qualifyingscore", "tee_gender", "teegender"),
    ("leagueduespayment", "type", "leagueduestype"),
]


def alter_type(table: str, column: str, enum: str) -> None:
    op.execute(
        f'ALTER TABLE "{table}" ALTER COLUMN "{column}"'
        f' TYPE {enum} USING "{column}"::text::{enum}'
    )


def upgrade() -> None:
    for table, column, duplicate in COLUMNS:
        alter_type(table, column, DUPLICATES[duplicate][0])
    for duplicate in DUPLICATES:
        op.execute(f"DROP TYPE {duplicate}")


def downgrade() -> None:
    for duplicate, (_, labels) in DUPLICATES.items():
        values = ", ".join(f"'{label}'" for label in labels)
        op.execute(f"CREATE TYPE {duplicate} AS ENUM ({values})")
    for table, column, duplicate in COLUMNS:
        alter_type(table, column, duplicate)
