"""make required columns NOT NULL, and link match rounds to their team

Revision ID: e64d55b7f73e
Revises: 8a88f4534cad
Create Date: 2026-12-08

The models require these columns; production allows NULL in them. None held a
NULL on 2026-12-08. matchroundlink.team_id gets the foreign key to team the
models declare; no row pointed at a missing team.
"""

from typing import Sequence, Union

from alembic import op

revision: str = "e64d55b7f73e"
down_revision: Union[str, Sequence[str], None] = "8a88f4534cad"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

NOT_NULL_COLUMNS = [
    ("flight", "locked"),
    ("flight", "secretary"),
    ("flight", "signup_start_date"),
    ("flight", "signup_stop_date"),
    ("flight", "start_date"),
    ("flight", "weeks"),
    ("handicapindex", "date_posted"),
    ("handicapindex", "golfer_id"),
    ("handicapindex", "handicap_index"),
    ("handicapindex", "round_id"),
    ("handicapindex", "round_number"),
    ("leagueduespayment", "golfer_id"),
    ("match", "away_team_id"),
    ("match", "flight_id"),
    ("match", "home_team_id"),
    ("qualifyingscore", "golfer_id"),
    ("teamgolferlink", "division_id"),
    ("tournament", "course_id"),
    ("tournamententryfeepayment", "golfer_id"),
    ("tournamententryfeepayment", "tournament_id"),
    ("user", "hashed_password"),
]


def upgrade() -> None:
    for table, column in NOT_NULL_COLUMNS:
        op.execute(f'ALTER TABLE "{table}" ALTER COLUMN "{column}" SET NOT NULL')
    op.create_foreign_key(
        "matchroundlink_team_id_fkey", "matchroundlink", "team", ["team_id"], ["id"]
    )


def downgrade() -> None:
    op.drop_constraint(
        "matchroundlink_team_id_fkey", "matchroundlink", type_="foreignkey"
    )
    for table, column in NOT_NULL_COLUMNS:
        op.execute(f'ALTER TABLE "{table}" ALTER COLUMN "{column}" DROP NOT NULL')
