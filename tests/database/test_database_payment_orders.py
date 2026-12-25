from datetime import datetime, timezone

import pytest
from sqlmodel import Session

from app.database import payment_orders as db_payment_orders
from app.models.golfer import Golfer, GolferAffiliation
from app.models.payment import LeagueDuesPayment, LeagueDuesType
from app.models.payment_order import (
    PaymentOrder,
    PaymentOrderItem,
    PaymentOrderKind,
    PaymentOrderStatus,
    PaymentOrderUpdate,
)

NOW = datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc)


@pytest.fixture()
def golfers(session: Session) -> list[Golfer]:
    golfers = [
        Golfer(name="Alice", affiliation=GolferAffiliation.APL_EMPLOYEE),
        Golfer(name="Bob", affiliation=GolferAffiliation.APL_EMPLOYEE),
    ]
    session.add_all(golfers)
    session.commit()
    return golfers


def new_order(paypal_order_id: str = "ORDER-1") -> PaymentOrder:
    return PaymentOrder(
        paypal_order_id=paypal_order_id,
        kind=PaymentOrderKind.LEAGUE_DUES,
        year=2026,
        amount=60.0,
        currency="USD",
        status=PaymentOrderStatus.CREATED,
        created_at=NOW,
        updated_at=NOW,
    )


def new_items(golfers: list[Golfer]) -> list[PaymentOrderItem]:
    return [
        PaymentOrderItem(
            order_id=0,
            golfer_id=golfer.id,
            description=f"Dues: {golfer.name}",
            amount=amount,
            league_dues_type=LeagueDuesType.TOURNAMENT_ONLY_DUES,
        )
        for golfer, amount in zip(golfers, (40.0, 20.0), strict=True)
    ]


def test_create_payment_order(session: Session, golfers):
    order = db_payment_orders.create_payment_order(
        session, new_order(), new_items(golfers)
    )

    assert order.id is not None
    items = db_payment_orders.get_payment_order_items(session, order.id)
    assert [(i.golfer_id, i.amount, i.order_id) for i in items] == [
        (golfers[0].id, 40.0, order.id),
        (golfers[1].id, 20.0, order.id),
    ]


def test_create_payment_order_does_not_commit(session: Session, golfers):
    db_payment_orders.create_payment_order(session, new_order(), new_items(golfers))
    session.rollback()

    assert db_payment_orders.get_payment_order_by_paypal_id(session, "ORDER-1") is None


def test_get_payment_order_by_paypal_id(session: Session, golfers):
    db_payment_orders.create_payment_order(session, new_order("ORDER-1"), [])
    second = db_payment_orders.create_payment_order(session, new_order("ORDER-2"), [])

    found = db_payment_orders.get_payment_order_by_paypal_id(session, "ORDER-2")

    assert found.id == second.id
    assert found.paypal_order_id == "ORDER-2"


def test_get_payment_order_by_paypal_id_not_found(session: Session):
    assert db_payment_orders.get_payment_order_by_paypal_id(session, "NOPE") is None


def test_get_payment_order_items_none(session: Session, golfers):
    order = db_payment_orders.create_payment_order(session, new_order(), [])

    assert db_payment_orders.get_payment_order_items(session, order.id) == []


def test_deleting_a_payment_record_keeps_the_item(session: Session, golfers):
    # A golfer leaving a team deletes their unpaid record (Q5 in #505)
    record = LeagueDuesPayment(
        golfer_id=golfers[0].id,
        year=2026,
        type=LeagueDuesType.FLIGHT_DUES,
        amount_due=40.0,
    )
    session.add(record)
    session.commit()
    item = new_items(golfers)[0]
    item.league_dues_payment_id = record.id
    order = db_payment_orders.create_payment_order(session, new_order(), [item])
    session.commit()

    session.delete(record)
    session.commit()

    (item,) = db_payment_orders.get_payment_order_items(session, order.id)
    session.refresh(item)
    assert item.league_dues_payment_id is None


def test_get_payment_order_for_update(session: Session, golfers):
    order = db_payment_orders.create_payment_order(session, new_order(), [])

    found = db_payment_orders.get_payment_order_by_paypal_id(
        session, "ORDER-1", for_update=True
    )

    assert found.id == order.id


def test_update_payment_order(session: Session, golfers):
    order = db_payment_orders.create_payment_order(session, new_order(), [])

    updated = db_payment_orders.update_payment_order(
        session,
        order.id,
        PaymentOrderUpdate(
            status=PaymentOrderStatus.RECORDED,
            capture_id="CAPTURE-1",
            captured_amount=60.0,
            payer_email="pat@example.com",
        ),
    )

    assert updated.status == PaymentOrderStatus.RECORDED
    assert (updated.capture_id, updated.captured_amount) == ("CAPTURE-1", 60.0)
    assert updated.payer_email == "pat@example.com"
    assert updated.payer_name is None  # unset fields keep their value
    assert updated.currency == "USD"


def test_update_payment_order_not_found(session: Session):
    assert (
        db_payment_orders.update_payment_order(
            session, 999999, PaymentOrderUpdate(status=PaymentOrderStatus.FAILED)
        )
        is None
    )


def test_set_item_league_dues_payment(session: Session, golfers):
    record = LeagueDuesPayment(
        golfer_id=golfers[0].id,
        year=2026,
        type=LeagueDuesType.TOURNAMENT_ONLY_DUES,
        amount_due=20.0,
    )
    session.add(record)
    order = db_payment_orders.create_payment_order(
        session, new_order(), new_items(golfers)
    )
    session.commit()
    item_id = db_payment_orders.get_payment_order_items(session, order.id)[0].id

    item = db_payment_orders.set_item_league_dues_payment(session, item_id, record.id)

    assert item.league_dues_payment_id == record.id
    session.rollback()  # not committed
    session.expire_all()
    items = db_payment_orders.get_payment_order_items(session, order.id)
    assert [i.league_dues_payment_id for i in items] == [None, None]


def test_set_item_league_dues_payment_not_found(session: Session):
    assert db_payment_orders.set_item_league_dues_payment(session, 999999, 1) is None
