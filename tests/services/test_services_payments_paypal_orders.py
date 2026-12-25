"""Creating PayPal orders (#507): every item checked, amounts from the database."""

import pytest
from sqlmodel import Session, select

from app.exceptions import ConflictError, NotFoundError, ValidationError
from app.integrations.paypal import PayPalError
from app.models.course import Course
from app.models.golfer import Golfer, GolferAffiliation
from app.models.payment import (
    LeagueDues,
    LeagueDuesPayment,
    LeagueDuesType,
    TournamentEntryFeePayment,
    TournamentEntryFeeType,
)
from app.models.payment_order import (
    LeagueDuesOrderCreate,
    PaymentOrder,
    PaymentOrderItem,
    PaymentOrderKind,
    PaymentOrderStatus,
    TournamentEntryFeeOrderCreate,
)
from app.models.tournament import Tournament
from app.services import payments as payments_service
from tests.paypal_fake import FakePayPalClient

YEAR = 2026
FLIGHT = LeagueDuesType.FLIGHT_DUES
TOURNAMENT_ONLY = LeagueDuesType.TOURNAMENT_ONLY_DUES


@pytest.fixture()
def golfers(session: Session) -> dict[str, Golfer]:
    golfers = {
        name: Golfer(name=name, affiliation=GolferAffiliation.APL_EMPLOYEE)
        for name in ("Alice", "Bob", "Carol")
    }
    session.add_all(golfers.values())
    session.add_all(
        [
            LeagueDues(year=YEAR, type=FLIGHT, amount=40.0),
            LeagueDues(year=YEAR, type=TOURNAMENT_ONLY, amount=20.0),
        ]
    )
    session.commit()
    return golfers


def add_dues_record(
    session: Session, golfer: Golfer, type: LeagueDuesType = FLIGHT, **fields
) -> LeagueDuesPayment:
    record = LeagueDuesPayment(
        golfer_id=golfer.id,
        year=YEAR,
        type=type,
        amount_due=fields.pop("amount_due", 40.0),
        **fields,
    )
    session.add(record)
    session.commit()
    return record


@pytest.fixture()
def tournament(session: Session) -> Tournament:
    course = Course(name="Course", year=YEAR)
    session.add(course)
    session.flush()
    tournament = Tournament(
        name="Spring Classic",
        course_id=course.id,
        year=YEAR,
        members_entry_fee=50.0,
        non_members_entry_fee=60.0,
    )
    session.add(tournament)
    session.commit()
    return tournament


def add_fee_record(
    session: Session, golfer: Golfer, tournament, **fields
) -> TournamentEntryFeePayment:
    record = TournamentEntryFeePayment(
        golfer_id=golfer.id,
        year=tournament.year,
        tournament_id=tournament.id,
        type=fields.pop("type", TournamentEntryFeeType.MEMBER_FEE),
        amount_due=fields.pop("amount_due", 50.0),
        **fields,
    )
    session.add(record)
    session.commit()
    return record


def dues_order(*items: tuple[Golfer, LeagueDuesType]) -> LeagueDuesOrderCreate:
    return LeagueDuesOrderCreate(
        kind="LEAGUE_DUES",
        year=YEAR,
        items=[{"golfer_id": golfer.id, "type": type} for golfer, type in items],
    )


def fees_order(tournament, *golfers: Golfer) -> TournamentEntryFeeOrderCreate:
    return TournamentEntryFeeOrderCreate(
        kind="TOURNAMENT_ENTRY_FEES",
        tournament_id=tournament.id,
        items=[{"golfer_id": golfer.id} for golfer in golfers],
    )


def stored_orders(session: Session) -> list[PaymentOrder]:
    return list(session.exec(select(PaymentOrder)).all())


@pytest.fixture()
def paypal() -> FakePayPalClient:
    return FakePayPalClient()


# --- League dues ----------------------------------------------------------------


def test_flight_dues_order(session: Session, paypal, golfers):
    alice, bob = golfers["Alice"], golfers["Bob"]
    alice_dues = add_dues_record(session, alice)
    bob_dues = add_dues_record(session, bob, amount_due=45.0)

    order = payments_service.create_paypal_order(
        session, paypal, dues_order((alice, FLIGHT), (bob, FLIGHT))
    )

    assert order.order_id == "FAKE-ORDER-1"
    assert order.kind == PaymentOrderKind.LEAGUE_DUES
    assert (order.year, order.tournament_id) == (YEAR, None)
    assert (order.amount, order.currency) == (85.0, "USD")
    assert order.status == PaymentOrderStatus.CREATED
    assert [(i.golfer_id, i.description, i.amount) for i in order.items] == [
        (alice.id, "Flight Dues 2026: Alice", 40.0),
        (bob.id, "Flight Dues 2026: Bob", 45.0),
    ]

    # What PayPal was asked for
    request = paypal.last_order()
    unit = request.purchase_units[0]
    assert request.intent == "CAPTURE"
    assert unit.description == "APL Golf League dues 2026"
    assert (unit.amount.currency_code, unit.amount.value) == ("USD", "85.00")
    assert unit.amount.breakdown.item_total.value == "85.00"
    assert [(i.name, i.unit_amount.value, i.quantity) for i in unit.items] == [
        ("Flight Dues 2026: Alice", "40.00", "1"),
        ("Flight Dues 2026: Bob", "45.00", "1"),
    ]
    context = request.payment_source.paypal.experience_context
    assert (context.brand_name, context.shipping_preference) == (
        "APL Golf League",
        "NO_SHIPPING",
    )
    assert paypal.created[0][1]  # a PayPal-Request-Id

    # The backend's record, committed
    session.rollback()
    (stored,) = stored_orders(session)
    assert stored.paypal_order_id == "FAKE-ORDER-1"
    assert stored.amount == 85.0
    items = session.exec(
        select(PaymentOrderItem).where(PaymentOrderItem.order_id == stored.id)
    ).all()
    assert {
        (i.golfer_id, i.league_dues_payment_id, i.league_dues_type) for i in items
    } == {
        (alice.id, alice_dues.id, FLIGHT),
        (bob.id, bob_dues.id, FLIGHT),
    }


def test_flight_dues_charge_what_is_left_after_a_partial_payment(
    session: Session, paypal, golfers
):
    add_dues_record(session, golfers["Alice"], amount_paid=15.0)

    order = payments_service.create_paypal_order(
        session, paypal, dues_order((golfers["Alice"], FLIGHT))
    )

    assert order.amount == 25.0


def test_flight_dues_need_a_flight_signup(session: Session, paypal, golfers):
    with pytest.raises(
        ValidationError, match="Alice isn't signed up for a flight in 2026"
    ):
        payments_service.create_paypal_order(
            session, paypal, dues_order((golfers["Alice"], FLIGHT))
        )
    assert paypal.created == []


def test_paid_flight_dues_are_a_conflict(session: Session, paypal, golfers):
    add_dues_record(session, golfers["Alice"], amount_paid=40.0, is_paid=True)

    with pytest.raises(
        ConflictError, match="Alice's flight dues for 2026 are already paid"
    ):
        payments_service.create_paypal_order(
            session, paypal, dues_order((golfers["Alice"], FLIGHT))
        )


def test_fully_paid_but_unmarked_dues_are_a_conflict(session: Session, paypal, golfers):
    add_dues_record(session, golfers["Alice"], amount_paid=40.0, is_paid=False)

    with pytest.raises(ConflictError, match="already paid"):
        payments_service.create_paypal_order(
            session, paypal, dues_order((golfers["Alice"], FLIGHT))
        )


def test_tournament_only_dues_without_a_signup(session: Session, paypal, golfers):
    order = payments_service.create_paypal_order(
        session, paypal, dues_order((golfers["Alice"], TOURNAMENT_ONLY))
    )

    assert order.amount == 20.0
    assert order.items[0].description == "Tournament-Only Dues 2026: Alice"
    session.rollback()
    item = session.exec(select(PaymentOrderItem)).one()
    assert item.league_dues_payment_id is None
    assert item.league_dues_type == TOURNAMENT_ONLY
    # No record until the order is captured
    assert session.exec(select(LeagueDuesPayment)).all() == []


def test_tournament_only_dues_use_an_existing_unpaid_record(
    session: Session, paypal, golfers
):
    record = add_dues_record(
        session, golfers["Alice"], TOURNAMENT_ONLY, amount_due=18.0
    )

    order = payments_service.create_paypal_order(
        session, paypal, dues_order((golfers["Alice"], TOURNAMENT_ONLY))
    )

    assert order.amount == 18.0
    session.rollback()
    item = session.exec(select(PaymentOrderItem)).one()
    assert item.league_dues_payment_id == record.id


def test_tournament_only_dues_already_paid(session: Session, paypal, golfers):
    add_dues_record(session, golfers["Alice"], TOURNAMENT_ONLY, is_paid=True)

    with pytest.raises(
        ConflictError, match="Alice's tournament-only dues for 2026 are already paid"
    ):
        payments_service.create_paypal_order(
            session, paypal, dues_order((golfers["Alice"], TOURNAMENT_ONLY))
        )


def test_tournament_only_dues_for_a_golfer_with_flight_dues(
    session: Session, paypal, golfers
):
    add_dues_record(session, golfers["Alice"])

    with pytest.raises(
        ValidationError, match="pay flight dues, which cover tournaments"
    ):
        payments_service.create_paypal_order(
            session, paypal, dues_order((golfers["Alice"], TOURNAMENT_ONLY))
        )


def test_tournament_only_dues_for_a_golfer_with_paid_flight_dues(
    session: Session, paypal, golfers
):
    add_dues_record(session, golfers["Alice"], is_paid=True)

    with pytest.raises(ConflictError, match="flight dues for 2026 are already paid"):
        payments_service.create_paypal_order(
            session, paypal, dues_order((golfers["Alice"], TOURNAMENT_ONLY))
        )


def test_flight_dues_after_paid_tournament_only_dues(session: Session, paypal, golfers):
    # Bought tournament-only dues, then joined a flight: the flight dues are
    # still owed
    add_dues_record(session, golfers["Alice"], TOURNAMENT_ONLY, is_paid=True)
    add_dues_record(session, golfers["Alice"])

    order = payments_service.create_paypal_order(
        session, paypal, dues_order((golfers["Alice"], FLIGHT))
    )

    assert order.amount == 40.0


def test_tournament_only_dues_need_an_amount(session: Session, paypal, golfers):
    order = LeagueDuesOrderCreate(
        kind="LEAGUE_DUES",
        year=2030,
        items=[{"golfer_id": golfers["Alice"].id, "type": TOURNAMENT_ONLY}],
    )

    with pytest.raises(
        ValidationError, match="No tournament-only dues amount is set for 2030"
    ):
        payments_service.create_paypal_order(session, paypal, order)


def test_tournament_only_dues_that_cost_nothing(session: Session, paypal, golfers):
    dues = session.exec(
        select(LeagueDues).where(LeagueDues.type == TOURNAMENT_ONLY)
    ).one()
    dues.amount = 0.0
    session.add(dues)
    session.commit()

    with pytest.raises(ValidationError, match="cost nothing"):
        payments_service.create_paypal_order(
            session, paypal, dues_order((golfers["Alice"], TOURNAMENT_ONLY))
        )


def test_dues_for_a_missing_golfer(session: Session, paypal, golfers):
    order = LeagueDuesOrderCreate(
        kind="LEAGUE_DUES", year=YEAR, items=[{"golfer_id": 999999, "type": FLIGHT}]
    )

    with pytest.raises(NotFoundError, match=r"Golfer \(id=999999\) not found"):
        payments_service.create_paypal_order(session, paypal, order)


def test_a_golfer_once_per_order(session: Session, paypal, golfers):
    alice = golfers["Alice"]
    add_dues_record(session, alice)

    with pytest.raises(ValidationError, match="in the order more than once"):
        payments_service.create_paypal_order(
            session, paypal, dues_order((alice, FLIGHT), (alice, TOURNAMENT_ONLY))
        )


def test_one_failing_item_creates_nothing(session: Session, paypal, golfers):
    add_dues_record(session, golfers["Alice"])
    add_dues_record(session, golfers["Bob"], is_paid=True)

    with pytest.raises(ConflictError, match="Bob's"):
        payments_service.create_paypal_order(
            session,
            paypal,
            dues_order((golfers["Alice"], FLIGHT), (golfers["Bob"], FLIGHT)),
        )

    assert paypal.created == []
    assert stored_orders(session) == []


def test_paypal_failure_stores_nothing(session: Session, paypal, golfers):
    add_dues_record(session, golfers["Alice"])
    paypal.error = PayPalError("PayPal didn't respond")

    with pytest.raises(PayPalError):
        payments_service.create_paypal_order(
            session, paypal, dues_order((golfers["Alice"], FLIGHT))
        )

    assert stored_orders(session) == []


def test_each_order_gets_its_own_request_id(session: Session, paypal, golfers):
    add_dues_record(session, golfers["Alice"])
    order = dues_order((golfers["Alice"], FLIGHT))

    first = payments_service.create_paypal_order(session, paypal, order)
    second = payments_service.create_paypal_order(session, paypal, order)

    # An abandoned order doesn't block another try
    assert first.order_id != second.order_id
    assert paypal.created[0][1] != paypal.created[1][1]


def test_long_golfer_names_fit_paypal(session: Session, paypal, golfers):
    golfer = golfers["Alice"]
    golfer.name = "A" * 200
    session.add(golfer)
    session.commit()
    add_dues_record(session, golfer)

    order = payments_service.create_paypal_order(
        session, paypal, dues_order((golfer, FLIGHT))
    )

    name = paypal.last_order().purchase_units[0].items[0].name
    assert len(name) == 127
    assert name.endswith("…")
    assert order.items[0].description.endswith("A" * 200)  # stored in full


def test_amounts_are_rounded_to_cents(session: Session, paypal, golfers):
    add_dues_record(session, golfers["Alice"], amount_due=33.333)
    add_dues_record(session, golfers["Bob"], amount_due=33.335)

    order = payments_service.create_paypal_order(
        session,
        paypal,
        dues_order((golfers["Alice"], FLIGHT), (golfers["Bob"], FLIGHT)),
    )

    unit = paypal.last_order().purchase_units[0]
    assert [i.unit_amount.value for i in unit.items] == ["33.33", "33.34"]
    assert unit.amount.value == "66.67"
    assert order.amount == 66.67


# --- Tournament entry fees ---------------------------------------------------------


def test_entry_fee_order(session: Session, paypal, golfers, tournament):
    alice, bob = golfers["Alice"], golfers["Bob"]
    alice_fee = add_fee_record(session, alice, tournament)
    bob_fee = add_fee_record(
        session,
        bob,
        tournament,
        type=TournamentEntryFeeType.NON_MEMBER_FEE,
        amount_due=60.0,
    )

    order = payments_service.create_paypal_order(
        session, paypal, fees_order(tournament, alice, bob)
    )

    assert order.kind == PaymentOrderKind.TOURNAMENT_ENTRY_FEES
    assert (order.year, order.tournament_id, order.amount) == (
        YEAR,
        tournament.id,
        110.0,
    )
    assert [(i.description, i.amount) for i in order.items] == [
        ("Spring Classic 2026 entry fee (member fee): Alice", 50.0),
        ("Spring Classic 2026 entry fee (non-member fee): Bob", 60.0),
    ]
    unit = paypal.last_order().purchase_units[0]
    assert unit.description == "APL Golf League entry fees: Spring Classic 2026"
    assert unit.amount.value == "110.00"

    session.rollback()
    items = session.exec(select(PaymentOrderItem)).all()
    assert {(i.golfer_id, i.tournament_entry_fee_payment_id) for i in items} == {
        (alice.id, alice_fee.id),
        (bob.id, bob_fee.id),
    }
    assert all(i.league_dues_type is None for i in items)


def test_entry_fee_needs_a_signup(session: Session, paypal, golfers, tournament):
    with pytest.raises(
        ValidationError, match=r"Alice isn't signed up for Spring Classic \(2026\)"
    ):
        payments_service.create_paypal_order(
            session, paypal, fees_order(tournament, golfers["Alice"])
        )


def test_paid_entry_fee_is_a_conflict(session: Session, paypal, golfers, tournament):
    add_fee_record(session, golfers["Alice"], tournament, is_paid=True)

    with pytest.raises(
        ConflictError,
        match=r"Alice's entry fee for Spring Classic \(2026\) is already paid",
    ):
        payments_service.create_paypal_order(
            session, paypal, fees_order(tournament, golfers["Alice"])
        )


def test_entry_fee_for_a_missing_tournament(session: Session, paypal, golfers):
    order = TournamentEntryFeeOrderCreate(
        kind="TOURNAMENT_ENTRY_FEES",
        tournament_id=999999,
        items=[{"golfer_id": golfers["Alice"].id}],
    )

    with pytest.raises(NotFoundError, match=r"Tournament \(id=999999\) not found"):
        payments_service.create_paypal_order(session, paypal, order)


def test_entry_fee_golfer_once_per_order(session: Session, paypal, golfers, tournament):
    add_fee_record(session, golfers["Alice"], tournament)

    with pytest.raises(ValidationError, match="more than once"):
        payments_service.create_paypal_order(
            session, paypal, fees_order(tournament, golfers["Alice"], golfers["Alice"])
        )
