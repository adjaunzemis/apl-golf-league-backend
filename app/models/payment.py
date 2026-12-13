from sqlalchemy import Column
from sqlalchemy import Enum as SAEnum
from sqlmodel import Field

from app.models.base import APLGLBaseModel, DisplayEnum


class LeagueDuesType(DisplayEnum):
    FLIGHT_DUES = "FLIGHT_DUES"
    TOURNAMENT_ONLY_DUES = "TOURNAMENT_ONLY_DUES"


LeagueDuesType._custom_labels = {
    LeagueDuesType.TOURNAMENT_ONLY_DUES: "Tournament-Only Dues"
}


class TournamentEntryFeeType(DisplayEnum):
    MEMBER_FEE = "MEMBER_FEE"
    NON_MEMBER_FEE = "NON_MEMBER_FEE"


TournamentEntryFeeType._custom_labels = {
    TournamentEntryFeeType.NON_MEMBER_FEE: "Non-Member Fee"
}


class PaymentMethod(DisplayEnum):
    CASH_OR_CHECK = "CASH_OR_CHECK"
    PAYPAL = "PAYPAL"
    EXEMPT = "EXEMPT"
    LINKED = "LINKED"


PaymentMethod._custom_labels = {PaymentMethod.PAYPAL: "PayPal"}


class LeagueDuesBase(APLGLBaseModel):
    year: int
    type: LeagueDuesType = Field(
        sa_column=Column(
            SAEnum(
                LeagueDuesType,
                name="league_dues_type_enum",
                native_enum=True,
                create_constraint=True,
            ),
            nullable=False,
        )
    )
    amount: float


class LeagueDues(LeagueDuesBase, table=True):
    id: int | None = Field(default=None, primary_key=True)


class LeagueDuesCreate(LeagueDuesBase):
    pass


class LeagueDuesUpdate(APLGLBaseModel):
    year: int | None = None
    type: LeagueDuesType | None = None
    amount: float | None = None


class LeagueDuesRead(LeagueDuesBase):
    id: int


class LeagueDuesPaymentBase(APLGLBaseModel):
    golfer_id: int = Field(default=None, foreign_key="golfer.id")
    year: int
    type: LeagueDuesType = Field(
        sa_column=Column(
            SAEnum(
                LeagueDuesType,
                name="league_dues_type_enum",
                native_enum=True,
                create_constraint=True,
            ),
            nullable=False,
        )
    )
    amount_due: float
    amount_paid: float | None = 0
    is_paid: bool | None = False
    linked_payment_id: int | None = None
    method: PaymentMethod | None = Field(
        sa_column=Column(
            SAEnum(
                PaymentMethod,
                name="payment_method_enum",
                native_enum=True,
                create_constraint=True,
            ),
            nullable=True,
        )
    )
    comment: str | None = None


class LeagueDuesPayment(LeagueDuesPaymentBase, table=True):
    id: int | None = Field(default=None, primary_key=True)


class LeagueDuesPaymentCreate(LeagueDuesPaymentBase):
    pass


class LeagueDuesPaymentUpdate(APLGLBaseModel):
    golfer_id: int | None = None
    year: int | None = None
    type: LeagueDuesType | None = None
    amount_due: float | None = None
    amount_paid: float | None = None
    is_paid: bool | None = None
    linked_payment_id: int | None = None
    method: PaymentMethod | None = None
    comment: str | None = None


class LeagueDuesPaymentRead(LeagueDuesPaymentBase):
    id: int


class TournamentEntryFeePaymentBase(APLGLBaseModel):
    golfer_id: int = Field(default=None, foreign_key="golfer.id")
    year: int
    tournament_id: int = Field(default=None, foreign_key="tournament.id")
    type: TournamentEntryFeeType = Field(
        sa_column=Column(
            SAEnum(
                TournamentEntryFeeType,
                name="tournament_entry_fee_type_enum",
                native_enum=True,
                create_constraint=True,
            ),
            nullable=False,
        )
    )
    amount_due: float
    amount_paid: float | None = 0
    is_paid: bool | None = False
    linked_payment_id: int | None = None
    method: PaymentMethod | None = Field(
        sa_column=Column(
            SAEnum(
                PaymentMethod,
                name="payment_method_enum",
                native_enum=True,
                create_constraint=True,
            ),
            nullable=True,
        )
    )
    comment: str | None = None


class TournamentEntryFeePayment(TournamentEntryFeePaymentBase, table=True):
    id: int | None = Field(default=None, primary_key=True)


class TournamentEntryFeePaymentCreate(TournamentEntryFeePaymentBase):
    pass


class TournamentEntryFeePaymentUpdate(TournamentEntryFeePaymentBase):
    golfer_id: int | None = None
    year: int | None = None
    tournament_id: int | None = None
    type: TournamentEntryFeeType | None = None
    amount_due: float | None = None
    amount_paid: float | None = None
    is_paid: bool | None = None
    linked_payment_id: int | None = None
    method: PaymentMethod | None = None
    comment: str | None = None


class TournamentEntryFeePaymentRead(TournamentEntryFeePaymentBase):
    id: int


class LeagueDuesPaypalTransactionItem(APLGLBaseModel):
    id: int | None = None
    golfer_id: int
    type: LeagueDuesType


class LeagueDuesPaypalTransaction(APLGLBaseModel):
    year: int
    amount: float
    description: str
    items: list[LeagueDuesPaypalTransactionItem]
    resource_id: str | None = None
    update_time: str | None = None
    payer_name: str | None = None
    payer_email: str | None = None


class TournamentEntryFeePaypalTransactionItem(APLGLBaseModel):
    id: int | None = None
    golfer_id: int
    type: TournamentEntryFeeType


class TournamentEntryFeePaypalTransaction(APLGLBaseModel):
    year: int
    tournament_id: int
    amount: float
    description: str
    items: list[TournamentEntryFeePaypalTransactionItem]
    resource_id: str | None = None
    update_time: str | None = None
    payer_name: str | None = None
    payer_email: str | None = None
