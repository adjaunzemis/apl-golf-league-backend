"""Payment rules: PayPal orders, recording PayPal transactions and treasurer
corrections."""

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal

from loguru import logger
from sqlmodel import Session

from app.database import golfers as db_golfers
from app.database import payment_orders as db_payment_orders
from app.database import payments as db_payments
from app.database import tournaments as db_tournaments
from app.exceptions import ConflictError, NotFoundError, ValidationError
from app.integrations.paypal import PayPalClient
from app.models.payment import (
    LeagueDuesPayment,
    LeagueDuesPaymentUpdate,
    LeagueDuesPaypalTransaction,
    LeagueDuesType,
    PaymentMethod,
    TournamentEntryFeePayment,
    TournamentEntryFeePaymentUpdate,
    TournamentEntryFeePaypalTransaction,
    TournamentEntryFeeType,
)
from app.models.payment_order import (
    LeagueDuesOrderCreate,
    PaymentOrder,
    PaymentOrderCreate,
    PaymentOrderItem,
    PaymentOrderItemRead,
    PaymentOrderKind,
    PaymentOrderRead,
    PaymentOrderStatus,
    TournamentEntryFeeOrderCreate,
)
from app.models.paypal import (
    PayPalAmount,
    PayPalAmountBreakdown,
    PayPalExperienceContext,
    PayPalItem,
    PayPalMoney,
    PayPalOrderRequest,
    PayPalPaymentSource,
    PayPalPurchaseUnitRequest,
    PayPalWallet,
)

BRAND_NAME = "APL Golf League"
PAYPAL_TEXT_LIMIT = 127


def _paypal_comment(
    transaction: LeagueDuesPaypalTransaction | TournamentEntryFeePaypalTransaction,
) -> str:
    return (
        f"{transaction.description} | {transaction.resource_id} | "
        f"{transaction.update_time} | {transaction.payer_name} | "
        f"{transaction.payer_email}"
    )


def record_league_dues_paypal_transaction(
    session: Session, transaction: LeagueDuesPaypalTransaction
) -> None:
    """Marks each item's dues paid by PayPal, creating the payment record if
    needed. Later items link to the first item's record.

    Each item is committed on its own, so items already recorded stay recorded
    if a later item fails (see #317). Nothing verifies the payment with PayPal
    (#380).
    """
    first_item_payment_id = None
    for item in transaction.items:
        payment_db = None
        if item.id is not None:
            payment_db = db_payments.get_league_dues_payment(session, item.id)

        if not payment_db:  # create new payment entry in database
            dues_amount = db_payments.get_league_dues_amount(
                session, transaction.year, item.type
            )
            payment_db = db_payments.create_league_dues_payment(
                session,
                LeagueDuesPayment(
                    golfer_id=item.golfer_id,
                    year=transaction.year,
                    type=item.type,
                    amount_due=dues_amount,
                ),
            )

        payment_update = LeagueDuesPaymentUpdate(
            amount_paid=payment_db.amount_due,  # TODO: validate from transaction
            is_paid=True,  # TODO: validate from transaction
            method=PaymentMethod.PAYPAL,
            comment=_paypal_comment(transaction),
        )
        if first_item_payment_id is not None:
            payment_update.linked_payment_id = first_item_payment_id
        payment_db = db_payments.update_league_dues_payment(
            session, payment_db.id, payment_update
        )
        session.commit()

        if first_item_payment_id is None:
            first_item_payment_id = payment_db.id


def record_tournament_entry_fee_paypal_transaction(
    session: Session, transaction: TournamentEntryFeePaypalTransaction
) -> None:
    """Marks each item's entry fee paid by PayPal, creating the payment record
    (at the member or non-member fee) if needed. Later items link to the first
    item's record.

    Each item is committed on its own, as for league dues (#317, #380).
    """
    first_item_payment_id = None
    for item in transaction.items:
        payment_db = None
        if item.id is not None:
            payment_db = db_payments.get_tournament_entry_fee_payment(session, item.id)

        if not payment_db:  # create new payment entry in database
            tournament_db = db_tournaments.get_by_id(session, transaction.tournament_id)
            if tournament_db is None:
                raise NotFoundError(
                    f"Tournament (id={transaction.tournament_id}) not found"
                )

            if item.type == TournamentEntryFeeType.MEMBER_FEE:
                entry_fee = tournament_db.members_entry_fee
            else:
                entry_fee = tournament_db.non_members_entry_fee

            payment_db = db_payments.create_tournament_entry_fee_payment(
                session,
                TournamentEntryFeePayment(
                    golfer_id=item.golfer_id,
                    year=transaction.year,
                    tournament_id=transaction.tournament_id,
                    type=item.type,
                    amount_due=entry_fee,
                ),
            )

        payment_update = TournamentEntryFeePaymentUpdate(
            amount_paid=payment_db.amount_due,  # TODO: validate from transaction
            is_paid=True,  # TODO: validate from transaction
            method=PaymentMethod.PAYPAL,
            comment=_paypal_comment(transaction),
        )
        if first_item_payment_id is not None:
            payment_update.linked_payment_id = first_item_payment_id
        payment_db = db_payments.update_tournament_entry_fee_payment(
            session, payment_db.id, payment_update
        )
        session.commit()

        if first_item_payment_id is None:
            first_item_payment_id = payment_db.id


def update_league_dues_payment(
    session: Session, payment_id: int, payment: LeagueDuesPaymentUpdate
) -> LeagueDuesPayment:
    """Raises NotFoundError if the payment doesn't exist."""
    payment_db = db_payments.update_league_dues_payment(session, payment_id, payment)
    if not payment_db:
        raise NotFoundError("Payment not found")
    session.commit()
    session.refresh(payment_db)
    return payment_db


def update_tournament_entry_fee_payment(
    session: Session, payment_id: int, payment: TournamentEntryFeePaymentUpdate
) -> TournamentEntryFeePayment:
    """Raises NotFoundError if the payment doesn't exist."""
    payment_db = db_payments.update_tournament_entry_fee_payment(
        session, payment_id, payment
    )
    if not payment_db:
        raise NotFoundError("Payment not found")
    session.commit()
    session.refresh(payment_db)
    return payment_db


# --- PayPal orders (#507) ------------------------------------------------------


@dataclass
class _OrderLine:
    """One item to charge, checked against the database."""

    golfer_id: int
    description: str
    amount: Decimal
    league_dues_payment_id: int | None = None
    league_dues_type: LeagueDuesType | None = None
    tournament_entry_fee_payment_id: int | None = None


def _money(amount: float) -> Decimal:
    return Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _paypal_text(text: str) -> str:
    """PayPal limits names and descriptions to 127 characters."""
    if len(text) <= PAYPAL_TEXT_LIMIT:
        return text
    return text[: PAYPAL_TEXT_LIMIT - 1] + "…"


def _amount_owed(amount_due: float, amount_paid: float | None) -> Decimal:
    return _money(amount_due) - _money(amount_paid or 0)


def _check_unique_golfers(golfer_ids: list[int]) -> None:
    seen = set()
    for golfer_id in golfer_ids:
        if golfer_id in seen:
            raise ValidationError(
                f"Golfer (id={golfer_id}) is in the order more than once"
            )
        seen.add(golfer_id)


def _get_golfer_name(session: Session, golfer_id: int) -> str:
    golfer = db_golfers.get_by_id(session, golfer_id)
    if golfer is None:
        raise NotFoundError(f"Golfer (id={golfer_id}) not found")
    return golfer.name


def _league_dues_line(
    session: Session, golfer_id: int, year: int, type: LeagueDuesType
) -> _OrderLine:
    name = _get_golfer_name(session, golfer_id)
    description = f"{type.label} {year}: {name}"
    records = db_payments.get_league_dues_payments_for_golfer(session, golfer_id, year)
    record = next((r for r in records if r.type == type), None)

    if type == LeagueDuesType.FLIGHT_DUES and record is None:
        raise ValidationError(
            f"{name} isn't signed up for a flight in {year}, so there are no "
            "flight dues to pay"
        )
    if type == LeagueDuesType.TOURNAMENT_ONLY_DUES:
        # Bought without a sign-up (Q1 in #505), but only once, and not by a
        # golfer whose flight dues already cover tournaments
        flight_dues = next(
            (r for r in records if r.type == LeagueDuesType.FLIGHT_DUES), None
        )
        if flight_dues is not None and flight_dues.is_paid:
            raise ConflictError(
                f"{name}'s flight dues for {year} are already paid, and cover "
                "tournaments"
            )
        if flight_dues is not None:
            raise ValidationError(
                f"{name} is signed up for a flight in {year}: pay flight dues, "
                "which cover tournaments too"
            )

    if record is not None:
        amount = _amount_owed(record.amount_due, record.amount_paid)
        if record.is_paid or amount <= 0:
            raise ConflictError(
                f"{name}'s {type.label.lower()} for {year} are already paid"
            )
        return _OrderLine(
            golfer_id=golfer_id,
            description=description,
            amount=amount,
            league_dues_payment_id=record.id,
            league_dues_type=type,
        )

    dues_amount = db_payments.find_league_dues_amount(session, year, type)
    if dues_amount is None:
        raise ValidationError(f"No {type.label.lower()} amount is set for {year}")
    if _money(dues_amount) <= 0:
        raise ValidationError(f"{type.label} for {year} cost nothing")
    return _OrderLine(
        golfer_id=golfer_id,
        description=description,
        amount=_money(dues_amount),
        league_dues_type=type,
    )


def _league_dues_lines(
    session: Session, order: LeagueDuesOrderCreate
) -> list[_OrderLine]:
    _check_unique_golfers([item.golfer_id for item in order.items])
    return [
        _league_dues_line(session, item.golfer_id, order.year, item.type)
        for item in order.items
    ]


def _entry_fee_lines(
    session: Session, order: TournamentEntryFeeOrderCreate
) -> tuple[int, str, list[_OrderLine]]:
    """The tournament's year and name, and a line for each golfer."""
    tournament = db_tournaments.get_by_id(session, order.tournament_id)
    if tournament is None:
        raise NotFoundError(f"Tournament (id={order.tournament_id}) not found")
    _check_unique_golfers([item.golfer_id for item in order.items])
    lines = []
    for item in order.items:
        name = _get_golfer_name(session, item.golfer_id)
        record = db_payments.find_tournament_entry_fee_payment(
            session, order.tournament_id, item.golfer_id
        )
        if record is None:
            raise ValidationError(
                f"{name} isn't signed up for {tournament.name} ({tournament.year}), "
                "so there's no entry fee to pay"
            )
        owed = _amount_owed(record.amount_due, record.amount_paid)
        if record.is_paid or owed <= 0:
            raise ConflictError(
                f"{name}'s entry fee for {tournament.name} ({tournament.year}) is "
                "already paid"
            )
        lines.append(
            _OrderLine(
                golfer_id=item.golfer_id,
                description=(
                    f"{tournament.name} {tournament.year} entry fee "
                    f"({record.type.label.lower()}): {name}"
                ),
                amount=owed,
                tournament_entry_fee_payment_id=record.id,
            )
        )
    return tournament.year, tournament.name, lines


def _paypal_order_request(
    description: str, lines: list[_OrderLine], currency: str
) -> PayPalOrderRequest:
    total = str(sum((line.amount for line in lines), Decimal("0.00")))
    return PayPalOrderRequest(
        purchase_units=[
            PayPalPurchaseUnitRequest(
                description=_paypal_text(description),
                amount=PayPalAmount(
                    currency_code=currency,
                    value=total,
                    breakdown=PayPalAmountBreakdown(
                        item_total=PayPalMoney(currency_code=currency, value=total)
                    ),
                ),
                items=[
                    PayPalItem(
                        name=_paypal_text(line.description),
                        unit_amount=PayPalMoney(
                            currency_code=currency, value=str(line.amount)
                        ),
                        category="DIGITAL_GOODS",
                    )
                    for line in lines
                ],
            )
        ],
        payment_source=PayPalPaymentSource(
            paypal=PayPalWallet(
                experience_context=PayPalExperienceContext(brand_name=BRAND_NAME)
            )
        ),
    )


def _payment_order_read(
    order: PaymentOrder, items: list[PaymentOrderItem]
) -> PaymentOrderRead:
    return PaymentOrderRead(
        order_id=order.paypal_order_id,
        kind=order.kind,
        year=order.year,
        tournament_id=order.tournament_id,
        amount=order.amount,
        currency=order.currency,
        status=order.status,
        items=[
            PaymentOrderItemRead(
                golfer_id=item.golfer_id,
                description=item.description,
                amount=item.amount,
            )
            for item in items
        ],
    )


def create_paypal_order(
    session: Session, paypal: PayPalClient, order: PaymentOrderCreate
) -> PaymentOrderRead:
    """Checks every item, works out the amounts from the database and creates
    the PayPal order, then stores the backend's record of it.

    Nothing is created at PayPal unless every item passes (#317): the golfer
    exists and is in the order once, the payment record from their sign-up
    exists (#394; tournament-only dues need none, Q1 in #505), and it isn't
    already paid (409, Q8). No money moves until the order is captured (#380).
    """
    if isinstance(order, LeagueDuesOrderCreate):
        kind = PaymentOrderKind.LEAGUE_DUES
        year = order.year
        tournament_id = None
        lines = _league_dues_lines(session, order)
        description = f"{BRAND_NAME} dues {year}"
    else:
        kind = PaymentOrderKind.TOURNAMENT_ENTRY_FEES
        tournament_id = order.tournament_id
        year, tournament_name, lines = _entry_fee_lines(session, order)
        description = f"{BRAND_NAME} entry fees: {tournament_name} {year}"

    request = _paypal_order_request(description, lines, paypal.currency)
    paypal_order = paypal.create_order(request, request_id=str(uuid.uuid4()))

    now = datetime.now(timezone.utc)
    order_db = PaymentOrder(
        paypal_order_id=paypal_order.id,
        kind=kind,
        year=year,
        tournament_id=tournament_id,
        amount=float(request.purchase_units[0].amount.value),
        currency=paypal.currency,
        status=PaymentOrderStatus.CREATED,
        created_at=now,
        updated_at=now,
    )
    items_db = [
        PaymentOrderItem(
            order_id=0,  # set when the order is stored
            golfer_id=line.golfer_id,
            description=line.description,
            amount=float(line.amount),
            league_dues_payment_id=line.league_dues_payment_id,
            league_dues_type=line.league_dues_type,
            tournament_entry_fee_payment_id=line.tournament_entry_fee_payment_id,
        )
        for line in lines
    ]
    order_db = db_payment_orders.create_payment_order(session, order_db, items_db)
    session.commit()
    session.refresh(order_db)
    logger.info(
        f"PayPal order {order_db.paypal_order_id} created: {kind.value} {year} "
        f"tournament={tournament_id} {order_db.amount:.2f} {order_db.currency}, "
        f"golfers {[line.golfer_id for line in lines]}"
    )
    return _payment_order_read(
        order_db, db_payment_orders.get_payment_order_items(session, order_db.id)
    )
