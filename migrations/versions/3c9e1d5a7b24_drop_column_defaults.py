"""drop the column defaults the models don't declare

Revision ID: 3c9e1d5a7b24
Revises: e64d55b7f73e
Create Date: 2026-12-08

Production has DEFAULT false on these columns. The models set False in Python
instead, and the app always sends the value, so the database default is
unused.
"""

from typing import Sequence, Union

from alembic import op

revision: str = "3c9e1d5a7b24"
down_revision: Union[str, Sequence[str], None] = "e64d55b7f73e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

DEFAULT_FALSE_COLUMNS = [
    ("tournament", "shamble"),
    ("user", "edit_flights"),
    ("user", "edit_payments"),
    ("user", "edit_tournaments"),
]


def upgrade() -> None:
    for table, column in DEFAULT_FALSE_COLUMNS:
        op.execute(f'ALTER TABLE "{table}" ALTER COLUMN "{column}" DROP DEFAULT')


def downgrade() -> None:
    for table, column in DEFAULT_FALSE_COLUMNS:
        op.execute(f'ALTER TABLE "{table}" ALTER COLUMN "{column}" SET DEFAULT false')
