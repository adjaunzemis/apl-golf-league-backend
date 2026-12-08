"""drop the 255-character limit on text, store timestamps with time zone

Revision ID: 8a88f4534cad
Revises: 6af304289538
Create Date: 2026-12-08

The models declare text columns without a length; production has
VARCHAR(255) from the MySQL conversion. Removing the limit doesn't rewrite
the table. handicapindex.date_posted is the one timestamp still without a time
zone; its values are UTC (the server's time zone), and the table was empty on
2026-12-08.

The downgrade fails if a value has grown past 255 characters.
"""

from typing import Sequence, Union

from alembic import op

revision: str = "8a88f4534cad"
down_revision: Union[str, Sequence[str], None] = "6af304289538"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# (table, column, type before this migration)
VARCHAR_COLUMNS = [
    ("course", "address", "VARCHAR(255)"),
    ("course", "name", "VARCHAR(255)"),
    ("course", "phone", "VARCHAR(255)"),
    ("course", "website", "VARCHAR(255)"),
    ("division", "name", "VARCHAR(255)"),
    ("flight", "logo_url", "VARCHAR(255)"),
    ("flight", "name", "VARCHAR(255)"),
    ("flight", "secretary", "VARCHAR(255)"),
    ("flight", "secretary_email", "VARCHAR(255)"),
    ("flight", "secretary_phone", "VARCHAR(255)"),
    ("flight", "tee_times", "VARCHAR(255)"),
    ("golfer", "email", "VARCHAR(255)"),
    ("golfer", "name", "VARCHAR(255)"),
    ("golfer", "phone", "VARCHAR(255)"),
    ("leagueduespayment", "comment", "VARCHAR(255)"),
    ("officer", "email", "VARCHAR(255)"),
    ("officer", "name", "VARCHAR(255)"),
    ("officer", "phone", "VARCHAR(255)"),
    ("officer", "role", "VARCHAR(255)"),
    ("qualifyingscore", "comment", "VARCHAR(255)"),
    ("qualifyingscore", "course_name", "VARCHAR(255)"),
    ("qualifyingscore", "tee_name", "VARCHAR(255)"),
    ("qualifyingscore", "track_name", "VARCHAR(255)"),
    ("team", "name", "VARCHAR(255)"),
    ("tee", "color", "VARCHAR(255)"),
    ("tee", "name", "VARCHAR(255)"),
    ("tournament", "logo_url", "VARCHAR(255)"),
    ("tournament", "name", "VARCHAR(255)"),
    ("tournament", "secretary", "VARCHAR(255)"),
    ("tournament", "secretary_email", "VARCHAR(255)"),
    ("tournament", "secretary_phone", "VARCHAR(255)"),
    ("tournamententryfeepayment", "comment", "VARCHAR(255)"),
    ("track", "name", "VARCHAR(255)"),
    ("user", "email", "VARCHAR(255)"),
    ("user", "hashed_password", "VARCHAR(255)"),
    ("user", "name", "VARCHAR(255)"),
    ("user", "username", "VARCHAR(255)"),
]
TIMESTAMPTZ_COLUMNS = [
    ("handicapindex", "date_posted"),
]


def upgrade() -> None:
    for table, column, _ in VARCHAR_COLUMNS:
        op.execute(f'ALTER TABLE "{table}" ALTER COLUMN "{column}" TYPE VARCHAR')
    for table, column in TIMESTAMPTZ_COLUMNS:
        op.execute(
            f'ALTER TABLE "{table}" ALTER COLUMN "{column}"'
            f" TYPE TIMESTAMP WITH TIME ZONE USING \"{column}\" AT TIME ZONE 'UTC'"
        )


def downgrade() -> None:
    for table, column in TIMESTAMPTZ_COLUMNS:
        op.execute(
            f'ALTER TABLE "{table}" ALTER COLUMN "{column}"'
            f" TYPE TIMESTAMP WITHOUT TIME ZONE USING \"{column}\" AT TIME ZONE 'UTC'"
        )
    for table, column, before in VARCHAR_COLUMNS:
        op.execute(f'ALTER TABLE "{table}" ALTER COLUMN "{column}" TYPE {before}')
