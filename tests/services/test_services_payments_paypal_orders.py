"""Creating PayPal orders (#507), with every item checked and the amounts from
the database, and capturing them (#380)."""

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
    PaymentMethod,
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
    paypal.fail("create_order", PayPalError("PayPal didn't respond"))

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


# --- Capture (#380) ----------------------------------------------------------------


def create_and_approve(session: Session, paypal: FakePayPalClient, order) -> str:
    created = payments_service.create_paypal_order(session, paypal, order)
    paypal.approve(created.order_id)
    return created.order_id


def stored_order(session: Session, order_id: str) -> PaymentOrder:
    session.expire_all()
    return session.exec(
        select(PaymentOrder).where(PaymentOrder.paypal_order_id == order_id)
    ).one()


def test_capture_flight_dues(session: Session, paypal, golfers):
    alice, bob = golfers["Alice"], golfers["Bob"]
    alice_dues = add_dues_record(session, alice)
    bob_dues = add_dues_record(session, bob, amount_due=45.0, amount_paid=5.0)
    order_id = create_and_approve(
        session, paypal, dues_order((alice, FLIGHT), (bob, FLIGHT))
    )

    receipt = payments_service.capture_paypal_order(session, paypal, order_id)

    assert receipt.status == PaymentOrderStatus.RECORDED
    assert (receipt.amount, receipt.captured_amount) == (80.0, 80.0)
    assert receipt.captured_at is not None
    assert paypal.captured == [(order_id, f"capture-{order_id}")]

    # Committed
    session.rollback()
    session.expire_all()
    alice_dues = session.get(LeagueDuesPayment, alice_dues.id)
    bob_dues = session.get(LeagueDuesPayment, bob_dues.id)
    assert (alice_dues.is_paid, alice_dues.amount_paid) == (True, 40.0)
    assert (bob_dues.is_paid, bob_dues.amount_paid) == (True, 45.0)
    assert alice_dues.method == bob_dues.method == PaymentMethod.PAYPAL
    assert alice_dues.linked_payment_id is None
    assert bob_dues.linked_payment_id == alice_dues.id
    assert alice_dues.comment.startswith(
        f"Flight Dues 2026: Alice | PayPal order {order_id}, capture "
        f"CAPTURE-{order_id} | "
    )
    assert alice_dues.comment.endswith("| Pat Payer | pat.payer@example.com")
    stored = stored_order(session, order_id)
    assert stored.status == PaymentOrderStatus.RECORDED
    assert (stored.capture_id, stored.captured_amount) == (f"CAPTURE-{order_id}", 80.0)
    assert (stored.payer_name, stored.payer_email) == (
        "Pat Payer",
        "pat.payer@example.com",
    )


def test_capture_tournament_only_dues_creates_the_record(
    session: Session, paypal, golfers
):
    alice = golfers["Alice"]
    order_id = create_and_approve(session, paypal, dues_order((alice, TOURNAMENT_ONLY)))

    payments_service.capture_paypal_order(session, paypal, order_id)

    session.rollback()
    record = session.exec(select(LeagueDuesPayment)).one()
    assert (record.golfer_id, record.year, record.type) == (
        alice.id,
        YEAR,
        TOURNAMENT_ONLY,
    )
    assert (record.amount_due, record.amount_paid, record.is_paid) == (20.0, 20.0, True)
    item = session.exec(select(PaymentOrderItem)).one()
    assert item.league_dues_payment_id == record.id


def test_capture_entry_fees(session: Session, paypal, golfers, tournament):
    alice, bob = golfers["Alice"], golfers["Bob"]
    alice_fee = add_fee_record(session, alice, tournament)
    bob_fee = add_fee_record(session, bob, tournament, amount_due=60.0)
    order_id = create_and_approve(session, paypal, fees_order(tournament, alice, bob))

    receipt = payments_service.capture_paypal_order(session, paypal, order_id)

    assert receipt.status == PaymentOrderStatus.RECORDED
    session.rollback()
    session.expire_all()
    alice_fee = session.get(TournamentEntryFeePayment, alice_fee.id)
    bob_fee = session.get(TournamentEntryFeePayment, bob_fee.id)
    assert (alice_fee.is_paid, alice_fee.amount_paid) == (True, 50.0)
    assert (bob_fee.is_paid, bob_fee.amount_paid) == (True, 60.0)
    assert bob_fee.linked_payment_id == alice_fee.id
    assert alice_fee.method == PaymentMethod.PAYPAL


def test_capture_again_returns_the_receipt(session: Session, paypal, golfers):
    add_dues_record(session, golfers["Alice"])
    order_id = create_and_approve(
        session, paypal, dues_order((golfers["Alice"], FLIGHT))
    )
    first = payments_service.capture_paypal_order(session, paypal, order_id)

    second = payments_service.capture_paypal_order(session, paypal, order_id)

    assert second == first
    assert len(paypal.captured) == 1


def test_capture_unknown_order(session: Session, paypal):
    with pytest.raises(NotFoundError, match="Payment order NOPE not found"):
        payments_service.capture_paypal_order(session, paypal, "NOPE")


def test_capture_refuses_an_item_paid_since(session: Session, paypal, golfers):
    record = add_dues_record(session, golfers["Alice"])
    order_id = create_and_approve(
        session, paypal, dues_order((golfers["Alice"], FLIGHT))
    )
    record.is_paid = True
    session.add(record)
    session.commit()

    with pytest.raises(
        ConflictError,
        match="Alice's flight dues for 2026 are already paid. Nothing was charged.",
    ):
        payments_service.capture_paypal_order(session, paypal, order_id)

    assert paypal.captured == []
    assert stored_order(session, order_id).status == PaymentOrderStatus.CREATED


def test_capture_refuses_a_record_removed_since(session: Session, paypal, golfers):
    # The golfer left the team, which deletes their unpaid dues (Q5 in #505)
    record = add_dues_record(session, golfers["Alice"])
    order_id = create_and_approve(
        session, paypal, dues_order((golfers["Alice"], FLIGHT))
    )
    session.delete(record)
    session.commit()

    with pytest.raises(ConflictError, match="isn't signed up for a flight"):
        payments_service.capture_paypal_order(session, paypal, order_id)

    assert paypal.captured == []


def test_capture_refuses_an_amount_changed_since(session: Session, paypal, golfers):
    record = add_dues_record(session, golfers["Alice"])
    order_id = create_and_approve(
        session, paypal, dues_order((golfers["Alice"], FLIGHT))
    )
    record.amount_due = 45.0
    session.add(record)
    session.commit()

    with pytest.raises(ConflictError, match="changed after this payment started"):
        payments_service.capture_paypal_order(session, paypal, order_id)

    assert paypal.captured == []


def test_second_order_for_the_same_dues_is_not_charged(
    session: Session, paypal, golfers
):
    add_dues_record(session, golfers["Alice"])
    order = dues_order((golfers["Alice"], FLIGHT))
    first = create_and_approve(session, paypal, order)
    second = create_and_approve(session, paypal, order)
    payments_service.capture_paypal_order(session, paypal, first)

    with pytest.raises(ConflictError, match="already paid. Nothing was charged"):
        payments_service.capture_paypal_order(session, paypal, second)

    assert [order_id for order_id, _ in paypal.captured] == [first]


def test_second_order_for_tournament_only_dues_is_not_charged(
    session: Session, paypal, golfers
):
    order = dues_order((golfers["Alice"], TOURNAMENT_ONLY))
    first = create_and_approve(session, paypal, order)
    second = create_and_approve(session, paypal, order)
    payments_service.capture_paypal_order(session, paypal, first)

    with pytest.raises(ConflictError, match="Nothing was charged"):
        payments_service.capture_paypal_order(session, paypal, second)

    assert len(session.exec(select(LeagueDuesPayment)).all()) == 1


def test_capture_refuses_an_order_whose_tournament_is_gone(
    session: Session, paypal, golfers, tournament
):
    add_fee_record(session, golfers["Alice"], tournament)
    order_id = create_and_approve(
        session, paypal, fees_order(tournament, golfers["Alice"])
    )
    stored = stored_order(session, order_id)
    stored.tournament_id = None
    session.add(stored)
    session.commit()

    with pytest.raises(ConflictError, match="tournament for this payment was deleted"):
        payments_service.capture_paypal_order(session, paypal, order_id)


def paypal_issue(issue: str, http_status: int = 422) -> PayPalError:
    return PayPalError(
        f"PayPal couldn't process the request ({issue})",
        http_status=http_status,
        name="UNPROCESSABLE_ENTITY",
        issues=[issue],
    )


def test_capture_before_approval(session: Session, paypal, golfers):
    add_dues_record(session, golfers["Alice"])
    order_id = create_and_approve(
        session, paypal, dues_order((golfers["Alice"], FLIGHT))
    )
    paypal.fail("capture_order", paypal_issue("ORDER_NOT_APPROVED"))

    with pytest.raises(ConflictError, match="hasn't approved this payment yet"):
        payments_service.capture_paypal_order(session, paypal, order_id)

    assert stored_order(session, order_id).status == PaymentOrderStatus.CREATED


def test_capture_with_a_declined_payment_method(session: Session, paypal, golfers):
    add_dues_record(session, golfers["Alice"])
    order_id = create_and_approve(
        session, paypal, dues_order((golfers["Alice"], FLIGHT))
    )
    paypal.fail("capture_order", paypal_issue("INSTRUMENT_DECLINED"))

    with pytest.raises(ConflictError, match="INSTRUMENT_DECLINED"):
        payments_service.capture_paypal_order(session, paypal, order_id)

    # The payer can choose another way to pay and approve again
    assert stored_order(session, order_id).status == PaymentOrderStatus.CREATED
    receipt = payments_service.capture_paypal_order(session, paypal, order_id)
    assert receipt.status == PaymentOrderStatus.RECORDED


def test_capture_already_made_at_paypal(session: Session, paypal, golfers):
    # An earlier capture went through at PayPal, but its answer never arrived
    record = add_dues_record(session, golfers["Alice"])
    order_id = create_and_approve(
        session, paypal, dues_order((golfers["Alice"], FLIGHT))
    )
    paypal.remote_status[order_id] = "COMPLETED"

    receipt = payments_service.capture_paypal_order(session, paypal, order_id)

    assert receipt.status == PaymentOrderStatus.RECORDED
    session.expire_all()
    assert session.get(LeagueDuesPayment, record.id).is_paid


def test_capture_timeout_after_paypal_captured(session: Session, paypal, golfers):
    add_dues_record(session, golfers["Alice"])
    order_id = create_and_approve(
        session, paypal, dues_order((golfers["Alice"], FLIGHT))
    )

    def capture_then_time_out():
        paypal.remote_status[order_id] = "COMPLETED"
        return PayPalError("PayPal didn't respond. Please try again in a few minutes.")

    paypal.fail("capture_order", capture_then_time_out())

    receipt = payments_service.capture_paypal_order(session, paypal, order_id)

    assert receipt.status == PaymentOrderStatus.RECORDED


def test_capture_timeout_before_paypal_captured(session: Session, paypal, golfers):
    add_dues_record(session, golfers["Alice"])
    order_id = create_and_approve(
        session, paypal, dues_order((golfers["Alice"], FLIGHT))
    )
    paypal.fail("capture_order", PayPalError("PayPal didn't respond."))

    with pytest.raises(PayPalError, match="didn't respond"):
        payments_service.capture_paypal_order(session, paypal, order_id)

    assert stored_order(session, order_id).status == PaymentOrderStatus.CREATED
    # Trying again captures it, with the same request id
    receipt = payments_service.capture_paypal_order(session, paypal, order_id)
    assert receipt.status == PaymentOrderStatus.RECORDED
    assert {request_id for _, request_id in paypal.captured} == {f"capture-{order_id}"}


def test_capture_timeout_and_paypal_unreachable(session: Session, paypal, golfers):
    add_dues_record(session, golfers["Alice"])
    order_id = create_and_approve(
        session, paypal, dues_order((golfers["Alice"], FLIGHT))
    )
    paypal.fail("capture_order", PayPalError("PayPal didn't respond."))
    paypal.fail("get_order", PayPalError("PayPal didn't respond."))

    with pytest.raises(PayPalError, match=f"Don't pay again.*{order_id}"):
        payments_service.capture_paypal_order(session, paypal, order_id)

    assert stored_order(session, order_id).status == PaymentOrderStatus.CREATED


def test_capture_paypal_server_error(session: Session, paypal, golfers):
    add_dues_record(session, golfers["Alice"])
    order_id = create_and_approve(
        session, paypal, dues_order((golfers["Alice"], FLIGHT))
    )
    paypal.fail("capture_order", paypal_issue("INTERNAL_SERVER_ERROR", 500))

    with pytest.raises(PayPalError, match="INTERNAL_SERVER_ERROR"):
        payments_service.capture_paypal_order(session, paypal, order_id)


def test_capture_refused_by_paypal(session: Session, paypal, golfers):
    add_dues_record(session, golfers["Alice"])
    order_id = create_and_approve(
        session, paypal, dues_order((golfers["Alice"], FLIGHT))
    )
    paypal.fail("capture_order", paypal_issue("PERMISSION_DENIED", 403))
    paypal.fail("get_order", AssertionError("a refusal needs no check"))

    with pytest.raises(PayPalError, match="PERMISSION_DENIED"):
        payments_service.capture_paypal_order(session, paypal, order_id)


def test_pending_capture_is_not_recorded(session: Session, paypal, golfers):
    record = add_dues_record(session, golfers["Alice"])
    order_id = create_and_approve(
        session, paypal, dues_order((golfers["Alice"], FLIGHT))
    )
    paypal.capture_status = "PENDING"

    receipt = payments_service.capture_paypal_order(session, paypal, order_id)

    assert receipt.status == PaymentOrderStatus.PENDING
    assert receipt.captured_amount == 40.0
    session.rollback()
    session.expire_all()
    assert not session.get(LeagueDuesPayment, record.id).is_paid
    assert payments_service.capture_paypal_order(session, paypal, order_id) == receipt
    assert len(paypal.captured) == 1


def test_declined_capture_fails_the_order(session: Session, paypal, golfers):
    record = add_dues_record(session, golfers["Alice"])
    order_id = create_and_approve(
        session, paypal, dues_order((golfers["Alice"], FLIGHT))
    )
    paypal.capture_status = "DECLINED"

    with pytest.raises(ConflictError, match="PayPal declined the payment"):
        payments_service.capture_paypal_order(session, paypal, order_id)

    session.rollback()
    assert stored_order(session, order_id).status == PaymentOrderStatus.FAILED
    assert not session.get(LeagueDuesPayment, record.id).is_paid
    with pytest.raises(ConflictError, match="didn't go through"):
        payments_service.capture_paypal_order(session, paypal, order_id)


@pytest.mark.parametrize(
    "value, currency, flagged",
    [
        ("40.00", "USD", None),
        ("35.00", "USD", "PayPal captured 35.00 USD, but 40.00 USD was expected"),
        ("40.00", "CAD", "PayPal captured 40.00 CAD, but 40.00 USD was expected"),
    ],
    ids=["same", "less", "other currency"],
)
def test_capture_amount_differences_are_recorded_and_flagged(
    session: Session, paypal, golfers, value, currency, flagged
):
    record = add_dues_record(session, golfers["Alice"])
    order_id = create_and_approve(
        session, paypal, dues_order((golfers["Alice"], FLIGHT))
    )
    paypal.captured_value = value
    paypal.captured_currency = currency

    receipt = payments_service.capture_paypal_order(session, paypal, order_id)

    assert receipt.status == PaymentOrderStatus.RECORDED
    assert receipt.captured_amount == float(value)
    session.expire_all()
    record = session.get(LeagueDuesPayment, record.id)
    assert record.is_paid
    if flagged:
        assert flagged in record.comment
        assert record.comment.endswith("check with the treasurer")
    else:
        assert "expected" not in record.comment


def test_capture_that_cannot_be_recorded(
    session: Session, paypal, golfers, monkeypatch
):
    alice, bob = golfers["Alice"], golfers["Bob"]
    alice_dues = add_dues_record(session, alice)
    add_dues_record(session, bob)
    order_id = create_and_approve(
        session, paypal, dues_order((alice, FLIGHT), (bob, FLIGHT))
    )
    real_update = payments_service.db_payments.update_league_dues_payment
    calls = []

    def fail_on_second(session, payment_id, payment):
        calls.append(payment_id)
        if len(calls) == 2:
            raise RuntimeError("database went away")
        return real_update(session, payment_id, payment)

    monkeypatch.setattr(
        payments_service.db_payments, "update_league_dues_payment", fail_on_second
    )

    receipt = payments_service.capture_paypal_order(session, paypal, order_id)

    # PayPal has the money: the order says so, and no record is half-updated
    assert receipt.status == PaymentOrderStatus.CAPTURED_NOT_RECORDED
    assert receipt.captured_amount == 80.0
    session.rollback()
    stored = stored_order(session, order_id)
    assert stored.status == PaymentOrderStatus.CAPTURED_NOT_RECORDED
    assert stored.capture_id == f"CAPTURE-{order_id}"
    assert not session.get(LeagueDuesPayment, alice_dues.id).is_paid
    # Capturing again returns the same receipt; it isn't charged twice
    assert payments_service.capture_paypal_order(session, paypal, order_id) == receipt
    assert len(paypal.captured) == 1


def test_capture_without_payer_details(session: Session, paypal, golfers):
    record = add_dues_record(session, golfers["Alice"])
    order_id = create_and_approve(
        session, paypal, dues_order((golfers["Alice"], FLIGHT))
    )
    paypal.payer = None

    payments_service.capture_paypal_order(session, paypal, order_id)

    stored = stored_order(session, order_id)
    assert (stored.payer_name, stored.payer_email) == (None, None)
    assert session.get(LeagueDuesPayment, record.id).is_paid
