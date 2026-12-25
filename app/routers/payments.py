from http import HTTPStatus

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlmodel import Session

from app.database import payments as db_payments
from app.dependencies import (
    get_current_active_user,
    get_paypal_client,
    get_sql_db_session,
)
from app.integrations.paypal import PayPalClient
from app.models.base import APLGLBaseModel
from app.models.payment import (
    LeagueDuesPaymentRead,
    LeagueDuesPaymentUpdate,
    LeagueDuesPaypalTransaction,
    LeagueDuesRead,
    LeagueDuesType,
    TournamentEntryFeePaymentRead,
    TournamentEntryFeePaymentUpdate,
    TournamentEntryFeePaypalTransaction,
    TournamentEntryFeeType,
)
from app.models.payment_order import PaymentOrderCreate, PaymentOrderRead
from app.models.paypal import PayPalConfig
from app.models.user import User
from app.services import payments as payments_service

router = APIRouter(prefix="/payments", tags=["Payments"])


class LeagueDuesPaymentData(LeagueDuesPaymentRead):
    golfer_name: str
    golfer_email: str | None


class LeagueDuesPaymentInfo(APLGLBaseModel):
    id: int
    golfer_id: int
    golfer_name: str
    year: int
    type: LeagueDuesType
    amount_due: float
    amount_paid: float
    is_paid: bool


class TournamentEntryFeePaymentData(TournamentEntryFeePaymentRead):
    golfer_name: str
    golfer_email: str | None


class TournamentEntryFeePaymentInfo(APLGLBaseModel):
    id: int
    golfer_id: int
    golfer_name: str
    year: int
    tournament_id: int
    type: TournamentEntryFeeType
    amount_due: float
    amount_paid: float
    is_paid: bool


@router.get("/paypal/config", response_model=PayPalConfig)
def read_paypal_config(
    *, paypal: PayPalClient = Depends(get_paypal_client)
) -> PayPalConfig:
    """The client id and currency for loading PayPal's JavaScript SDK. They
    match this server's PayPal environment: sandbox on staging, live in
    production. 503 if PayPal isn't set up here."""
    return PayPalConfig(
        client_id=paypal.client_id,
        environment=paypal.environment,
        currency=paypal.currency,
    )


@router.post(
    "/paypal/orders",
    response_model=PaymentOrderRead,
    status_code=HTTPStatus.CREATED,
)
def create_paypal_order(
    *,
    session: Session = Depends(get_sql_db_session),
    paypal: PayPalClient = Depends(get_paypal_client),
    order: PaymentOrderCreate = Body(...),
) -> PaymentOrderRead:
    """Creates a PayPal order for league dues or tournament entry fees, with the
    amounts from the database. Call it from the PayPal buttons' `createOrder`
    and return `order_id`. No login: anyone may pay for a golfer (Q6 in #505).
    """
    return payments_service.create_paypal_order(session, paypal, order)


@router.post("/paypal/orders/{order_id}/capture", response_model=PaymentOrderRead)
def capture_paypal_order(
    *,
    session: Session = Depends(get_sql_db_session),
    paypal: PayPalClient = Depends(get_paypal_client),
    order_id: str,
) -> PaymentOrderRead:
    """Captures a PayPal order the payer approved, and records the payments.
    Call it from the PayPal buttons' `onApprove`. Calling it again returns the
    same receipt. No login (Q6 in #505).

    - 200 with `status` RECORDED: paid and on record. CAPTURED_NOT_RECORDED:
      paid, but the treasurer has to record it (quote `order_id`). PENDING:
      PayPal holds the money for now.
    - 409 when nothing was charged: an item changed since the order was
      created, PayPal hasn't approved it, or PayPal declined the payment
      method (the detail then contains INSTRUMENT_DECLINED: restart the
      PayPal flow).
    - 502 if PayPal failed. The detail says whether to try again.
    """
    return payments_service.capture_paypal_order(session, paypal, order_id)


@router.get("/dues/amounts", response_model=list[LeagueDuesRead])
def read_league_dues_amounts_for_year(
    *, session: Session = Depends(get_sql_db_session), year: int
):
    return db_payments.get_league_dues(session, year)


@router.get("/dues/info", response_model=list[LeagueDuesPaymentInfo])
def read_league_dues_payment_info_for_year(
    *, session: Session = Depends(get_sql_db_session), year: int
):
    payment_query_data = db_payments.get_league_dues_payments_with_golfers(
        session, year
    )
    return [
        LeagueDuesPaymentInfo(
            id=payment_db.id,
            golfer_id=payment_db.golfer_id,
            golfer_name=golfer_db.name,
            year=payment_db.year,
            type=payment_db.type,
            amount_due=payment_db.amount_due,
            amount_paid=payment_db.amount_paid,
            is_paid=payment_db.is_paid,
        )
        for payment_db, golfer_db in payment_query_data
    ]


@router.get("/dues/data", response_model=list[LeagueDuesPaymentData])
def read_league_dues_payment_data_for_year(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    year: int,
):
    if not current_user.edit_payments:
        raise HTTPException(
            status_code=HTTPStatus.FORBIDDEN,
            detail="User not authorized to view payments",
        )
    payment_query_data = db_payments.get_league_dues_payments_with_golfers(
        session, year
    )
    return [
        LeagueDuesPaymentData(
            id=payment_db.id,
            golfer_id=payment_db.golfer_id,
            golfer_name=golfer_db.name,
            golfer_email=golfer_db.email,
            year=payment_db.year,
            type=payment_db.type,
            amount_due=payment_db.amount_due,
            amount_paid=payment_db.amount_paid,
            is_paid=payment_db.is_paid,
            linked_payment_id=payment_db.linked_payment_id,
            method=payment_db.method,
            comment=payment_db.comment,
        )
        for payment_db, golfer_db in payment_query_data
    ]


@router.post("/dues", status_code=HTTPStatus.NO_CONTENT)
def post_league_dues_paypal_transaction(
    *,
    session: Session = Depends(get_sql_db_session),
    transaction: LeagueDuesPaypalTransaction = Body(...),
) -> None:
    # Every error becomes a generic 500 (#317)
    try:
        payments_service.record_league_dues_paypal_transaction(session, transaction)
    except Exception as e:
        raise HTTPException(
            status_code=HTTPStatus.INTERNAL_SERVER_ERROR,
            detail="Unexpected error processing PayPal transaction - please contact treasurer or webmaster!",
        ) from e


@router.patch("/dues/{payment_id}", response_model=LeagueDuesPaymentRead)
def update_league_dues_payment(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    payment_id: int,
    payment: LeagueDuesPaymentUpdate,
):
    if not current_user.edit_payments:
        raise HTTPException(
            status_code=HTTPStatus.FORBIDDEN,
            detail="User not authorized to update payments",
        )
    return payments_service.update_league_dues_payment(session, payment_id, payment)


@router.get(
    "/fees/info/{tournament_id}", response_model=list[TournamentEntryFeePaymentInfo]
)
def read_tournament_entry_fees_payment_info(
    *, session: Session = Depends(get_sql_db_session), tournament_id: int
):
    payment_query_data = db_payments.get_tournament_entry_fee_payments_with_golfers(
        session, tournament_id
    )
    return [
        TournamentEntryFeePaymentInfo(
            id=payment_db.id,
            golfer_id=payment_db.golfer_id,
            golfer_name=golfer_db.name,
            year=payment_db.year,
            tournament_id=payment_db.tournament_id,
            type=payment_db.type,
            amount_due=payment_db.amount_due,
            amount_paid=payment_db.amount_paid,
            is_paid=payment_db.is_paid,
        )
        for payment_db, golfer_db in payment_query_data
    ]


@router.get(
    "/fees/data/{tournament_id}", response_model=list[TournamentEntryFeePaymentData]
)
def read_tournament_entry_fee_payment_data(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    tournament_id: int,
):
    if not current_user.edit_payments:
        raise HTTPException(
            status_code=HTTPStatus.FORBIDDEN,
            detail="User not authorized to view payments",
        )
    payment_query_data = db_payments.get_tournament_entry_fee_payments_with_golfers(
        session, tournament_id
    )
    return [
        TournamentEntryFeePaymentData(
            id=payment_db.id,
            golfer_id=payment_db.golfer_id,
            golfer_name=golfer_db.name,
            golfer_email=golfer_db.email,
            year=payment_db.year,
            tournament_id=payment_db.tournament_id,
            type=payment_db.type,
            amount_due=payment_db.amount_due,
            amount_paid=payment_db.amount_paid,
            is_paid=payment_db.is_paid,
            linked_payment_id=payment_db.linked_payment_id,
            method=payment_db.method,
            comment=payment_db.comment,
        )
        for payment_db, golfer_db in payment_query_data
    ]


@router.post("/fees", status_code=HTTPStatus.NO_CONTENT)
def post_tournament_entry_fee_paypal_transaction(
    *,
    session: Session = Depends(get_sql_db_session),
    transaction: TournamentEntryFeePaypalTransaction = Body(...),
) -> None:
    # Every error becomes a generic 500 (#317)
    try:
        payments_service.record_tournament_entry_fee_paypal_transaction(
            session, transaction
        )
    except Exception as e:
        raise HTTPException(
            status_code=HTTPStatus.INTERNAL_SERVER_ERROR,
            detail="Unexpected error processing PayPal transaction - please contact treasurer or webmaster!",
        ) from e


@router.patch("/fees/{payment_id}", response_model=TournamentEntryFeePaymentRead)
def update_tournament_entry_fee_payment(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    payment_id: int,
    payment: TournamentEntryFeePaymentUpdate,
):
    if not current_user.edit_payments:
        raise HTTPException(
            status_code=HTTPStatus.FORBIDDEN,
            detail="User not authorized to update payments",
        )
    return payments_service.update_tournament_entry_fee_payment(
        session, payment_id, payment
    )
