"""Payment orders: what a payer is paying for through PayPal (#505, #507).

The backend creates the PayPal order and keeps its own record of it here: the
golfers, the payment records the order pays and the amounts, all worked out
from the database. When the order is captured (#380), the payments are
recorded from this record and PayPal's capture response, never from what the
browser sends.

An order is for one kind of payment (Q7 in #505): league dues for one year, or
entry fees for one tournament.
"""

from datetime import datetime
from typing import Annotated, Literal

from sqlalchemy import Column, DateTime, Index
from sqlalchemy import Enum as SAEnum
from sqlmodel import Field

from app.models.base import APLGLBaseModel, DisplayEnum
from app.models.payment import LeagueDuesType

MAX_ORDER_ITEMS = 20


class PaymentOrderKind(DisplayEnum):
    LEAGUE_DUES = "LEAGUE_DUES"
    TOURNAMENT_ENTRY_FEES = "TOURNAMENT_ENTRY_FEES"


class PaymentOrderStatus(DisplayEnum):
    CREATED = "CREATED"  # PayPal order created; the payer hasn't paid yet
    PENDING = "PENDING"  # captured, but PayPal holds the money (e.g. an eCheck)
    RECORDED = "RECORDED"  # captured, and the payments are recorded
    CAPTURED_NOT_RECORDED = "CAPTURED_NOT_RECORDED"  # paid; the treasurer records
    FAILED = "FAILED"  # PayPal declined or voided the payment


# --- Tables --------------------------------------------------------------------


class PaymentOrder(APLGLBaseModel, table=True):
    __tablename__ = "payment_order"

    id: int | None = Field(default=None, primary_key=True)
    paypal_order_id: str = Field(unique=True, description="PayPal's order id")
    kind: PaymentOrderKind = Field(
        sa_column=Column(
            SAEnum(
                PaymentOrderKind,
                name="payment_order_kind_enum",
                native_enum=True,
                create_constraint=True,
            ),
            nullable=False,
        )
    )
    year: int
    tournament_id: int | None = Field(
        default=None, foreign_key="tournament.id", ondelete="SET NULL", nullable=True
    )
    amount: float = Field(description="Total, as sent to PayPal")
    currency: str
    status: PaymentOrderStatus = Field(
        sa_column=Column(
            SAEnum(
                PaymentOrderStatus,
                name="payment_order_status_enum",
                native_enum=True,
                create_constraint=True,
            ),
            nullable=False,
        )
    )
    created_at: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False)
    )
    updated_at: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False)
    )
    # From PayPal's capture response (#380)
    capture_id: str | None = Field(default=None, description="PayPal's capture id")
    captured_amount: float | None = None
    captured_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )
    payer_name: str | None = None
    payer_email: str | None = None


class PaymentOrderUpdate(APLGLBaseModel):
    status: PaymentOrderStatus | None = None
    updated_at: datetime | None = None
    capture_id: str | None = None
    captured_amount: float | None = None
    captured_at: datetime | None = None
    payer_name: str | None = None
    payer_email: str | None = None


class PaymentOrderItem(APLGLBaseModel, table=True):
    """One golfer's dues or entry fee in an order.

    It points at the payment record it pays. Tournament-only dues are bought
    without a sign-up (Q1 in #505), so they may have no record yet; capture
    creates it. Dues items always keep their `league_dues_type`.

    A golfer who leaves a team loses their unpaid records (Q5), so the links
    to payment records are set to NULL rather than blocking that. Capture then
    finds the record gone and refuses to take the money.
    """

    __tablename__ = "payment_order_item"
    __table_args__ = (Index("ix_payment_order_item_order_id", "order_id"),)

    id: int | None = Field(default=None, primary_key=True)
    order_id: int = Field(foreign_key="payment_order.id", ondelete="CASCADE")
    golfer_id: int = Field(foreign_key="golfer.id")
    description: str
    amount: float
    league_dues_payment_id: int | None = Field(
        default=None,
        foreign_key="leagueduespayment.id",
        ondelete="SET NULL",
        nullable=True,
    )
    league_dues_type: LeagueDuesType | None = Field(
        default=None,
        sa_column=Column(
            SAEnum(
                LeagueDuesType,
                name="league_dues_type_enum",
                native_enum=True,
                create_constraint=True,
            ),
            nullable=True,
        ),
    )
    tournament_entry_fee_payment_id: int | None = Field(
        default=None,
        foreign_key="tournamententryfeepayment.id",
        ondelete="SET NULL",
        nullable=True,
    )


# --- Requests ------------------------------------------------------------------


class LeagueDuesOrderItemCreate(APLGLBaseModel):
    golfer_id: int
    type: LeagueDuesType


class LeagueDuesOrderCreate(APLGLBaseModel):
    """Pay league dues for one year. Flight dues need the record created when
    the golfer joined a flight team; tournament-only dues don't (Q1 in #505)."""

    kind: Literal["LEAGUE_DUES"]
    year: int
    items: list[LeagueDuesOrderItemCreate] = Field(
        min_length=1, max_length=MAX_ORDER_ITEMS
    )


class TournamentEntryFeeOrderItemCreate(APLGLBaseModel):
    golfer_id: int


class TournamentEntryFeeOrderCreate(APLGLBaseModel):
    """Pay entry fees for one tournament. Each golfer needs the record created
    when they joined a team for it, which also fixes member or non-member fee."""

    kind: Literal["TOURNAMENT_ENTRY_FEES"]
    tournament_id: int
    items: list[TournamentEntryFeeOrderItemCreate] = Field(
        min_length=1, max_length=MAX_ORDER_ITEMS
    )


PaymentOrderCreate = Annotated[
    LeagueDuesOrderCreate | TournamentEntryFeeOrderCreate,
    Field(discriminator="kind"),
]


# --- Responses -----------------------------------------------------------------


class PaymentOrderItemRead(APLGLBaseModel):
    golfer_id: int
    description: str
    amount: float


class PaymentOrderRead(APLGLBaseModel):
    """`order_id` is PayPal's: return it from the PayPal buttons' `createOrder`.

    After capture, `status` says what happened: `RECORDED` (paid and on
    record), `CAPTURED_NOT_RECORDED` (paid, but the treasurer has to record
    it: quote `order_id`), or `PENDING` (PayPal holds the money for now).
    """

    order_id: str
    kind: PaymentOrderKind
    year: int
    tournament_id: int | None
    amount: float
    currency: str
    status: PaymentOrderStatus
    items: list[PaymentOrderItemRead]
    captured_amount: float | None = None
    captured_at: datetime | None = None
