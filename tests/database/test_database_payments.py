import pytest
from sqlalchemy.exc import NoResultFound
from sqlmodel import Session

from app.database import payments as db_payments
from app.models.course import Course
from app.models.golfer import Golfer, GolferAffiliation
from app.models.payment import (
    LeagueDues,
    LeagueDuesPayment,
    LeagueDuesPaymentUpdate,
    LeagueDuesType,
    TournamentEntryFeePayment,
    TournamentEntryFeePaymentUpdate,
    TournamentEntryFeeType,
)
from app.models.tournament import Tournament


@pytest.fixture()
def golfer(session: Session) -> Golfer:
    golfer = Golfer(name="Alice", affiliation=GolferAffiliation.APL_EMPLOYEE)
    session.add(golfer)
    session.commit()
    return golfer


@pytest.fixture()
def dues_payment(session: Session, golfer: Golfer) -> LeagueDuesPayment:
    session.add_all(
        [
            LeagueDues(year=2024, type=LeagueDuesType.FLIGHT_DUES, amount=40.0),
            LeagueDues(year=2023, type=LeagueDuesType.FLIGHT_DUES, amount=35.0),
        ]
    )
    payment = LeagueDuesPayment(
        golfer_id=golfer.id, year=2024, type=LeagueDuesType.FLIGHT_DUES, amount_due=40.0
    )
    session.add(payment)
    session.commit()
    return payment


@pytest.fixture()
def fee_payment(session: Session, golfer: Golfer) -> TournamentEntryFeePayment:
    course = Course(name="Course", year=2024)
    session.add(course)
    session.flush()
    tournament = Tournament(name="Tournament", year=2024, course_id=course.id)
    session.add(tournament)
    session.flush()
    payment = TournamentEntryFeePayment(
        golfer_id=golfer.id,
        year=2024,
        tournament_id=tournament.id,
        type=TournamentEntryFeeType.MEMBER_FEE,
        amount_due=50.0,
    )
    session.add(payment)
    session.commit()
    return payment


def test_get_league_dues(session: Session, dues_payment):
    assert [d.amount for d in db_payments.get_league_dues(session, 2024)] == [40.0]
    assert db_payments.get_league_dues(session, 2000) == []


def test_get_league_dues_amount(session: Session, dues_payment):
    amount = db_payments.get_league_dues_amount(
        session, 2023, LeagueDuesType.FLIGHT_DUES
    )
    assert amount == 35.0


def test_get_league_dues_amount_missing_raises(session: Session, dues_payment):
    with pytest.raises(NoResultFound):
        db_payments.get_league_dues_amount(
            session, 2024, LeagueDuesType.TOURNAMENT_ONLY_DUES
        )


def test_get_league_dues_payments_with_golfers(session: Session, dues_payment, golfer):
    (row,) = db_payments.get_league_dues_payments_with_golfers(session, 2024)
    payment, payment_golfer = row
    assert payment.id == dues_payment.id
    assert payment_golfer.name == "Alice"
    assert db_payments.get_league_dues_payments_with_golfers(session, 2000) == []


def test_create_and_get_league_dues_payment(session: Session, golfer):
    payment = db_payments.create_league_dues_payment(
        session,
        LeagueDuesPayment(
            golfer_id=golfer.id,
            year=2025,
            type=LeagueDuesType.FLIGHT_DUES,
            amount_due=45.0,
        ),
    )
    assert payment.id is not None
    assert db_payments.get_league_dues_payment(session, payment.id).amount_due == 45.0
    assert db_payments.get_league_dues_payment(session, 99999) is None


@pytest.mark.parametrize("dues_type", list(LeagueDuesType))
def test_league_dues_payment_stores_type(session: Session, golfer, dues_type):
    payment = db_payments.create_league_dues_payment(
        session,
        LeagueDuesPayment(
            golfer_id=golfer.id, year=2025, type=dues_type, amount_due=45.0
        ),
    )
    session.commit()
    session.expire_all()  # read the stored value, not the object in the session

    assert db_payments.get_league_dues_payment(session, payment.id).type == dues_type


def test_update_league_dues_payment(session: Session, dues_payment):
    payment = db_payments.update_league_dues_payment(
        session, dues_payment.id, LeagueDuesPaymentUpdate(is_paid=True)
    )
    assert payment.is_paid
    assert payment.amount_due == 40.0  # unset fields unchanged
    assert (
        db_payments.update_league_dues_payment(
            session, 99999, LeagueDuesPaymentUpdate(is_paid=True)
        )
        is None
    )


def test_get_tournament_entry_fee_payments_with_golfers(session: Session, fee_payment):
    (row,) = db_payments.get_tournament_entry_fee_payments_with_golfers(
        session, fee_payment.tournament_id
    )
    assert row[0].id == fee_payment.id
    assert row[1].name == "Alice"
    assert (
        db_payments.get_tournament_entry_fee_payments_with_golfers(session, 99999) == []
    )


def test_create_and_update_tournament_entry_fee_payment(session: Session, fee_payment):
    created = db_payments.create_tournament_entry_fee_payment(
        session,
        TournamentEntryFeePayment(
            golfer_id=fee_payment.golfer_id,
            year=2024,
            tournament_id=fee_payment.tournament_id,
            type=TournamentEntryFeeType.NON_MEMBER_FEE,
            amount_due=60.0,
        ),
    )
    assert created.id is not None

    updated = db_payments.update_tournament_entry_fee_payment(
        session, created.id, TournamentEntryFeePaymentUpdate(is_paid=True)
    )
    assert updated.is_paid
    assert db_payments.get_tournament_entry_fee_payment(session, created.id).is_paid
    assert (
        db_payments.update_tournament_entry_fee_payment(
            session, 99999, TournamentEntryFeePaymentUpdate(is_paid=True)
        )
        is None
    )


def test_writes_do_not_commit(session: Session, dues_payment, fee_payment):
    db_payments.update_league_dues_payment(
        session, dues_payment.id, LeagueDuesPaymentUpdate(is_paid=True)
    )
    db_payments.update_tournament_entry_fee_payment(
        session, fee_payment.id, TournamentEntryFeePaymentUpdate(is_paid=True)
    )
    session.rollback()
    assert not db_payments.get_league_dues_payment(session, dues_payment.id).is_paid
    assert not db_payments.get_tournament_entry_fee_payment(
        session, fee_payment.id
    ).is_paid


def test_find_league_dues_amount(session: Session, dues_payment):
    assert (
        db_payments.find_league_dues_amount(session, 2024, LeagueDuesType.FLIGHT_DUES)
        == 40.0
    )
    assert (
        db_payments.find_league_dues_amount(
            session, 2024, LeagueDuesType.TOURNAMENT_ONLY_DUES
        )
        is None
    )
    assert (
        db_payments.find_league_dues_amount(session, 2030, LeagueDuesType.FLIGHT_DUES)
        is None
    )


def test_get_league_dues_payments_for_golfer(
    session: Session, golfer: Golfer, dues_payment
):
    other_type = LeagueDuesPayment(
        golfer_id=golfer.id,
        year=2024,
        type=LeagueDuesType.TOURNAMENT_ONLY_DUES,
        amount_due=20.0,
    )
    other_year = LeagueDuesPayment(
        golfer_id=golfer.id, year=2023, type=LeagueDuesType.FLIGHT_DUES, amount_due=35.0
    )
    session.add_all([other_type, other_year])
    session.commit()

    payments = db_payments.get_league_dues_payments_for_golfer(session, golfer.id, 2024)

    assert [p.id for p in payments] == [dues_payment.id, other_type.id]
    assert (
        db_payments.get_league_dues_payments_for_golfer(session, golfer.id, 2020) == []
    )
