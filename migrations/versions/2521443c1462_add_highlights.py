"""add the highlight table

Revision ID: 2521443c1462
Revises: 01b5e65ee4bb
Create Date: 2026-12-25

Highlights are stored (#479): officers' own (kudos), and automatic ones added
when scores are posted. Each can point at a golfer, team, flight, tournament,
match and round; deleting any of them deletes its highlights. A new, empty
table: the downgrade drops it and its two enum types.
"""

from typing import Sequence, Union

import sqlalchemy as sa
import sqlmodel.sql.sqltypes
from alembic import op

revision: str = "2521443c1462"
down_revision: Union[str, Sequence[str], None] = "01b5e65ee4bb"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "highlight",
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("golfer_id", sa.Integer(), nullable=True),
        sa.Column("team_id", sa.Integer(), nullable=True),
        sa.Column("flight_id", sa.Integer(), nullable=True),
        sa.Column("tournament_id", sa.Integer(), nullable=True),
        sa.Column("match_id", sa.Integer(), nullable=True),
        sa.Column("round_id", sa.Integer(), nullable=True),
        sa.Column("week", sa.Integer(), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "kind",
            sa.Enum(
                "HOLE_IN_ONE",
                "ALBATROSS",
                "EAGLE",
                "LOW_GROSS_ROUND",
                "LOW_NET_ROUND",
                "WIN_STREAK",
                "UPSET",
                "CLOSE_WIN",
                "KUDOS",
                name="highlight_kind_enum",
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column(
            "source",
            sa.Enum(
                "AUTO", "MANUAL", name="highlight_source_enum", create_constraint=True
            ),
            nullable=False,
        ),
        sa.Column("occurred_on", sa.Date(), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("message", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("hidden", sa.Boolean(), nullable=False),
        sa.Column("dedupe_key", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("created_by_user_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"], ["user.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["flight_id"], ["flight.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["golfer_id"], ["golfer.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["match_id"], ["match.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["round_id"], ["round.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["team_id"], ["team.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["tournament_id"], ["tournament.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["year"],
            ["season.year"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("dedupe_key"),
    )
    op.create_index("ix_highlight_flight_id", "highlight", ["flight_id"], unique=False)
    op.create_index("ix_highlight_golfer_id", "highlight", ["golfer_id"], unique=False)
    op.create_index("ix_highlight_match_id", "highlight", ["match_id"], unique=False)
    op.create_index("ix_highlight_round_id", "highlight", ["round_id"], unique=False)
    op.create_index("ix_highlight_team_id", "highlight", ["team_id"], unique=False)
    op.create_index(
        "ix_highlight_tournament_id", "highlight", ["tournament_id"], unique=False
    )
    op.create_index(
        "ix_highlight_year_occurred_on",
        "highlight",
        ["year", "occurred_on"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_highlight_year_occurred_on", table_name="highlight")
    op.drop_index("ix_highlight_tournament_id", table_name="highlight")
    op.drop_index("ix_highlight_team_id", table_name="highlight")
    op.drop_index("ix_highlight_round_id", table_name="highlight")
    op.drop_index("ix_highlight_match_id", table_name="highlight")
    op.drop_index("ix_highlight_golfer_id", table_name="highlight")
    op.drop_index("ix_highlight_flight_id", table_name="highlight")
    op.drop_table("highlight")
    sa.Enum(name="highlight_source_enum").drop(op.get_bind(), checkfirst=False)
    sa.Enum(name="highlight_kind_enum").drop(op.get_bind(), checkfirst=False)
