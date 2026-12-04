import pytest
from sqlalchemy.exc import NoResultFound
from sqlmodel import Session, select

from app.exceptions import NotFoundError
from app.models.course import Course
from app.models.golfer import Golfer, GolferAffiliation
from app.models.payment import (
    LeagueDues,
    LeagueDuesPayment,
    LeagueDuesPaymentUpdate,
    LeagueDuesPaypalTransaction,
    LeagueDuesPaypalTransactionItem,
    LeagueDuesType,
    PaymentMethod,
    TournamentEntryFeePayment,
    TournamentEntryFeePaymentUpdate,
    TournamentEntryFeePaypalTransaction,
    TournamentEntryFeePaypalTransactionItem,
    TournamentEntryFeeType,
)
from app.models.tournament import Tournament
from app.services import payments as payments_service

PAYPAL = {
    "amount": 100.0,
    "description": "Dues",
    "resource_id": "PAYPAL-123",
    "update_time": "2024-04-01T12:00:00Z",
    "payer_name": "Alice",
    "payer_email": "alice@example.com",
}


@pytest.fixture()
def golfer_ids(session: Session) -> list[int]:
    golfers = [
        Golfer(name="Alice", affiliation=GolferAffiliation.APL_EMPLOYEE),
        Golfer(name="Bob", affiliation=GolferAffiliation.APL_RETIREE),
    ]
    session.add_all(golfers)
    session.add(LeagueDues(year=2024, type=LeagueDuesType.FLIGHT_DUES, amount=40.0))
    session.commit()
    return [g.id for g in golfers]


@pytest.fixture()
def tournament(session: Session) -> Tournament:
    course = Course(name="Course", year=2024)
    session.add(course)
    session.flush()
    tournament = Tournament(
        name="Tournament",
        course_id=course.id,
        year=2024,
        members_entry_fee=50.0,
        non_members_entry_fee=60.0,
    )
    session.add(tournament)
    session.commit()
    return tournament


def dues_items(*items: tuple[int, LeagueDuesType]) -> LeagueDuesPaypalTransaction:
    return LeagueDuesPaypalTransaction(
        year=2024,
        items=[
            LeagueDuesPaypalTransactionItem(golfer_id=golfer_id, type=type)
            for golfer_id, type in items
        ],
        **PAYPAL,
    )


def test_record_dues_creates_links_and_commits(golfer_ids, session: Session):
    one, two = golfer_ids
    payments_service.record_league_dues_paypal_transaction(
        session,
        dues_items(
            (one, LeagueDuesType.FLIGHT_DUES), (two, LeagueDuesType.FLIGHT_DUES)
        ),
    )
    session.rollback()
    payments = {p.golfer_id: p for p in session.exec(select(LeagueDuesPayment)).all()}
    first, second = payments[one], payments[two]
    for payment in (first, second):
        assert (payment.amount_due, payment.amount_paid, payment.is_paid) == (
            40.0,
            40.0,
            True,
        )
        assert payment.method == PaymentMethod.PAYPAL
        assert payment.comment == (
            "Dues | PAYPAL-123 | 2024-04-01T12:00:00Z | Alice | alice@example.com"
        )
    assert first.linked_payment_id is None
    assert second.linked_payment_id == first.id


def test_record_dues_keeps_earlier_items_on_error(golfer_ids, session: Session):
    one, two = golfer_ids
    # No tournament-only dues amount is configured for 2024
    with pytest.raises(NoResultFound):
        payments_service.record_league_dues_paypal_transaction(
            session,
            dues_items(
                (one, LeagueDuesType.FLIGHT_DUES),
                (two, LeagueDuesType.TOURNAMENT_ONLY_DUES),
            ),
        )
    session.rollback()
    assert [p.golfer_id for p in session.exec(select(LeagueDuesPayment)).all()] == [one]


def fee_items(
    tournament_id: int, *items: tuple[int | None, int, TournamentEntryFeeType]
) -> TournamentEntryFeePaypalTransaction:
    return TournamentEntryFeePaypalTransaction(
        year=2024,
        tournament_id=tournament_id,
        items=[
            TournamentEntryFeePaypalTransactionItem(id=id, golfer_id=g, type=t)
            for id, g, t in items
        ],
        **PAYPAL,
    )


def test_record_fees_member_and_non_member(
    golfer_ids, tournament: Tournament, session: Session
):
    one, two = golfer_ids
    payments_service.record_tournament_entry_fee_paypal_transaction(
        session,
        fee_items(
            tournament.id,
            (None, one, TournamentEntryFeeType.MEMBER_FEE),
            (None, two, TournamentEntryFeeType.NON_MEMBER_FEE),
        ),
    )
    session.rollback()
    fees = {
        p.golfer_id: (p.amount_due, p.amount_paid, p.is_paid)
        for p in session.exec(select(TournamentEntryFeePayment)).all()
    }
    assert fees == {one: (50.0, 50.0, True), two: (60.0, 60.0, True)}


def test_record_fees_unknown_tournament(golfer_ids, session: Session):
    with pytest.raises(NotFoundError, match=r"Tournament \(id=99999\) not found"):
        payments_service.record_tournament_entry_fee_paypal_transaction(
            session,
            fee_items(99999, (None, golfer_ids[0], TournamentEntryFeeType.MEMBER_FEE)),
        )


def test_update_payments(golfer_ids, tournament: Tournament, session: Session):
    dues = LeagueDuesPayment(
        golfer_id=golfer_ids[0],
        year=2024,
        type=LeagueDuesType.FLIGHT_DUES,
        amount_due=40.0,
    )
    fee = TournamentEntryFeePayment(
        golfer_id=golfer_ids[0],
        year=2024,
        tournament_id=tournament.id,
        type=TournamentEntryFeeType.MEMBER_FEE,
        amount_due=50.0,
    )
    session.add_all([dues, fee])
    session.commit()

    payments_service.update_league_dues_payment(
        session, dues.id, LeagueDuesPaymentUpdate(is_paid=True)
    )
    payments_service.update_tournament_entry_fee_payment(
        session,
        fee.id,
        TournamentEntryFeePaymentUpdate.model_validate(
            fee.model_dump() | {"is_paid": True}
        ),
    )
    session.rollback()
    session.expire_all()
    assert session.get(LeagueDuesPayment, dues.id).is_paid
    assert session.get(TournamentEntryFeePayment, fee.id).is_paid


def test_update_payment_not_found(session: Session):
    with pytest.raises(NotFoundError, match="Payment not found"):
        payments_service.update_league_dues_payment(
            session, 99999, LeagueDuesPaymentUpdate(is_paid=True)
        )
