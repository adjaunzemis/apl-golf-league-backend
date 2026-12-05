"""Payment rules: recording PayPal transactions and treasurer corrections."""

from sqlmodel import Session

from app.database import payments as db_payments
from app.database import tournaments as db_tournaments
from app.exceptions import NotFoundError
from app.models.payment import (
    LeagueDuesPayment,
    LeagueDuesPaymentUpdate,
    LeagueDuesPaypalTransaction,
    PaymentMethod,
    TournamentEntryFeePayment,
    TournamentEntryFeePaymentUpdate,
    TournamentEntryFeePaypalTransaction,
    TournamentEntryFeeType,
)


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
