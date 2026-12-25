"""Payment orders (#507): the backend's record of each PayPal order."""

from sqlmodel import Session, select

from app.models.payment_order import (
    PaymentOrder,
    PaymentOrderItem,
    PaymentOrderUpdate,
)


def create_payment_order(
    session: Session, order: PaymentOrder, items: list[PaymentOrderItem]
) -> PaymentOrder:
    """Adds the order and its items; sets each item's `order_id`."""
    session.add(order)
    session.flush()
    for item in items:
        item.order_id = order.id
        session.add(item)
    session.flush()
    session.refresh(order)
    return order


def get_payment_order_by_paypal_id(
    session: Session, paypal_order_id: str, *, for_update: bool = False
) -> PaymentOrder | None:
    """With `for_update`, locks the row until the transaction ends, so two
    captures of one order run one after the other (PostgreSQL; SQLite ignores
    it)."""
    query = select(PaymentOrder).where(PaymentOrder.paypal_order_id == paypal_order_id)
    if for_update:
        query = query.with_for_update()
    return session.exec(query).one_or_none()


def update_payment_order(
    session: Session, order_id: int, update: PaymentOrderUpdate
) -> PaymentOrder | None:
    order = session.get(PaymentOrder, order_id)
    if order is None:
        return None
    for key, value in update.model_dump(exclude_unset=True).items():
        setattr(order, key, value)
    session.add(order)
    session.flush()
    session.refresh(order)
    return order


def set_item_league_dues_payment(
    session: Session, item_id: int, league_dues_payment_id: int
) -> PaymentOrderItem | None:
    """Links an item to the dues record its capture created."""
    item = session.get(PaymentOrderItem, item_id)
    if item is None:
        return None
    item.league_dues_payment_id = league_dues_payment_id
    session.add(item)
    session.flush()
    return item


def get_payment_order_items(session: Session, order_id: int) -> list[PaymentOrderItem]:
    return list(
        session.exec(
            select(PaymentOrderItem)
            .where(PaymentOrderItem.order_id == order_id)
            .order_by(PaymentOrderItem.id)
        ).all()
    )
