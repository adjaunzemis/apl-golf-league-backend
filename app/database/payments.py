from sqlmodel import Session, select

from app.models.golfer import Golfer
from app.models.payment import (
    LeagueDues,
    LeagueDuesPayment,
    LeagueDuesPaymentUpdate,
    LeagueDuesType,
    TournamentEntryFeePayment,
    TournamentEntryFeePaymentUpdate,
)

# --- League dues ---------------------------------------------------------------


def get_league_dues(session: Session, year: int) -> list[LeagueDues]:
    return list(session.exec(select(LeagueDues).where(LeagueDues.year == year)).all())


def get_league_dues_amount(session: Session, year: int, type: LeagueDuesType) -> float:
    """Returns the dues amount for the given year and type.

    Raises `sqlalchemy.exc.NoResultFound` if no amount is configured.
    """
    return session.exec(
        select(LeagueDues.amount)
        .where(LeagueDues.year == year)
        .where(LeagueDues.type == type)
    ).one()


def find_league_dues_amount(
    session: Session, year: int, type: LeagueDuesType
) -> float | None:
    """The dues amount for the given year and type, or None if none is set."""
    return session.exec(
        select(LeagueDues.amount)
        .where(LeagueDues.year == year)
        .where(LeagueDues.type == type)
    ).one_or_none()


def get_league_dues_payments_for_golfer(
    session: Session, golfer_id: int, year: int
) -> list[LeagueDuesPayment]:
    """All of a golfer's dues payments for a year, of any type."""
    return list(
        session.exec(
            select(LeagueDuesPayment)
            .where(LeagueDuesPayment.golfer_id == golfer_id)
            .where(LeagueDuesPayment.year == year)
            .order_by(LeagueDuesPayment.id)
        ).all()
    )


def get_league_dues_payments_with_golfers(
    session: Session, year: int
) -> list[tuple[LeagueDuesPayment, Golfer]]:
    return list(
        session.exec(
            select(LeagueDuesPayment, Golfer)
            .join(Golfer, onclause=Golfer.id == LeagueDuesPayment.golfer_id)
            .where(LeagueDuesPayment.year == year)
        ).all()
    )


def get_league_dues_payment(
    session: Session, payment_id: int
) -> LeagueDuesPayment | None:
    return session.get(LeagueDuesPayment, payment_id)


def create_league_dues_payment(
    session: Session, payment: LeagueDuesPayment
) -> LeagueDuesPayment:
    session.add(payment)
    session.flush()
    session.refresh(payment)
    return payment


def update_league_dues_payment(
    session: Session, payment_id: int, payment: LeagueDuesPaymentUpdate
) -> LeagueDuesPayment | None:
    payment_db = get_league_dues_payment(session, payment_id)
    if payment_db is None:
        return None
    for key, value in payment.model_dump(exclude_unset=True).items():
        setattr(payment_db, key, value)
    session.add(payment_db)
    session.flush()
    session.refresh(payment_db)
    return payment_db


# --- Tournament entry fees -----------------------------------------------------


def get_tournament_entry_fee_payments_with_golfers(
    session: Session, tournament_id: int
) -> list[tuple[TournamentEntryFeePayment, Golfer]]:
    return list(
        session.exec(
            select(TournamentEntryFeePayment, Golfer)
            .join(Golfer, onclause=Golfer.id == TournamentEntryFeePayment.golfer_id)
            .where(TournamentEntryFeePayment.tournament_id == tournament_id)
        ).all()
    )


def get_tournament_entry_fee_payment(
    session: Session, payment_id: int
) -> TournamentEntryFeePayment | None:
    return session.get(TournamentEntryFeePayment, payment_id)


def create_tournament_entry_fee_payment(
    session: Session, payment: TournamentEntryFeePayment
) -> TournamentEntryFeePayment:
    session.add(payment)
    session.flush()
    session.refresh(payment)
    return payment


def update_tournament_entry_fee_payment(
    session: Session, payment_id: int, payment: TournamentEntryFeePaymentUpdate
) -> TournamentEntryFeePayment | None:
    payment_db = get_tournament_entry_fee_payment(session, payment_id)
    if payment_db is None:
        return None
    for key, value in payment.model_dump(exclude_unset=True).items():
        setattr(payment_db, key, value)
    session.add(payment_db)
    session.flush()
    session.refresh(payment_db)
    return payment_db


def find_league_dues_payment(
    session: Session, golfer_id: int, year: int, type: LeagueDuesType | None = None
) -> LeagueDuesPayment | None:
    """A golfer's dues payment for a year, optionally of one type.

    Raises `sqlalchemy.exc.MultipleResultsFound` if `type` is omitted and the
    golfer has more than one dues payment that year.
    """
    query = (
        select(LeagueDuesPayment)
        .where(LeagueDuesPayment.golfer_id == golfer_id)
        .where(LeagueDuesPayment.year == year)
    )
    if type is not None:
        query = query.where(LeagueDuesPayment.type == type)
    return session.exec(query).one_or_none()


def delete_league_dues_payment(session: Session, payment: LeagueDuesPayment) -> None:
    session.delete(payment)
    session.flush()


def find_tournament_entry_fee_payment(
    session: Session, tournament_id: int, golfer_id: int
) -> TournamentEntryFeePayment | None:
    return session.exec(
        select(TournamentEntryFeePayment)
        .where(TournamentEntryFeePayment.tournament_id == tournament_id)
        .where(TournamentEntryFeePayment.golfer_id == golfer_id)
    ).one_or_none()


def delete_tournament_entry_fee_payment(
    session: Session, payment: TournamentEntryFeePayment
) -> None:
    session.delete(payment)
    session.flush()
