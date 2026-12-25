"""add PayPal capture details to payment_order

Revision ID: fada7c740c09
Revises: b3c67478b084
Create Date: 2026-12-25

Capturing an order (#380) stores what PayPal reported: the capture id, the
amount captured, when, and the payer's name and email. All nullable, since an
order has none of them until it's captured.
"""

from typing import Sequence, Union

import sqlalchemy as sa
import sqlmodel.sql.sqltypes
from alembic import op

revision: str = "fada7c740c09"
down_revision: Union[str, Sequence[str], None] = "b3c67478b084"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "payment_order",
        sa.Column("capture_id", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
    )
    op.add_column(
        "payment_order", sa.Column("captured_amount", sa.Float(), nullable=True)
    )
    op.add_column(
        "payment_order",
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "payment_order",
        sa.Column("payer_name", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
    )
    op.add_column(
        "payment_order",
        sa.Column("payer_email", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("payment_order", "payer_email")
    op.drop_column("payment_order", "payer_name")
    op.drop_column("payment_order", "captured_at")
    op.drop_column("payment_order", "captured_amount")
    op.drop_column("payment_order", "capture_id")
