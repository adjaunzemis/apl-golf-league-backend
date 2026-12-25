"""add the payment_order and payment_order_item tables

Revision ID: b3c67478b084
Revises: 01b5e65ee4bb
Create Date: 2026-12-25

The backend creates PayPal orders and keeps its own record of each (#507):
what kind it is, the total, its status, and one item per golfer pointing at
the payment record it pays. New, empty tables: the downgrade drops them and
their two new enum types. Items reuse the existing league_dues_type_enum, which
is neither created nor dropped here.
"""

from typing import Sequence, Union

import sqlalchemy as sa
import sqlmodel.sql.sqltypes
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b3c67478b084"
down_revision: Union[str, Sequence[str], None] = "01b5e65ee4bb"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "payment_order",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "paypal_order_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False
        ),
        sa.Column(
            "kind",
            sa.Enum(
                "LEAGUE_DUES",
                "TOURNAMENT_ENTRY_FEES",
                name="payment_order_kind_enum",
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("tournament_id", sa.Integer(), nullable=True),
        sa.Column("amount", sa.Float(), nullable=False),
        sa.Column("currency", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "CREATED",
                "PENDING",
                "RECORDED",
                "CAPTURED_NOT_RECORDED",
                "FAILED",
                name="payment_order_status_enum",
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tournament_id"], ["tournament.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("paypal_order_id"),
    )
    op.create_table(
        "payment_order_item",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("order_id", sa.Integer(), nullable=False),
        sa.Column("golfer_id", sa.Integer(), nullable=False),
        sa.Column("description", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("amount", sa.Float(), nullable=False),
        sa.Column("league_dues_payment_id", sa.Integer(), nullable=True),
        sa.Column(
            "league_dues_type",
            postgresql.ENUM(
                "FLIGHT_DUES",
                "TOURNAMENT_ONLY_DUES",
                name="league_dues_type_enum",
                create_type=False,
            ),
            nullable=True,
        ),
        sa.Column("tournament_entry_fee_payment_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["golfer_id"], ["golfer.id"]),
        sa.ForeignKeyConstraint(
            ["league_dues_payment_id"], ["leagueduespayment.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["order_id"], ["payment_order.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["tournament_entry_fee_payment_id"],
            ["tournamententryfeepayment.id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_payment_order_item_order_id",
        "payment_order_item",
        ["order_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_payment_order_item_order_id", table_name="payment_order_item")
    op.drop_table("payment_order_item")
    op.drop_table("payment_order")
    sa.Enum(name="payment_order_status_enum").drop(op.get_bind(), checkfirst=True)
    sa.Enum(name="payment_order_kind_enum").drop(op.get_bind(), checkfirst=True)
