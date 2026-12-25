"""Payment orders (#507): the backend's record of each PayPal order."""

from sqlmodel import Session, select

from app.models.payment_order import PaymentOrder, PaymentOrderItem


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
    session: Session, paypal_order_id: str
) -> PaymentOrder | None:
    return session.exec(
        select(PaymentOrder).where(PaymentOrder.paypal_order_id == paypal_order_id)
    ).one_or_none()


def get_payment_order_items(session: Session, order_id: int) -> list[PaymentOrderItem]:
    return list(
        session.exec(
            select(PaymentOrderItem)
            .where(PaymentOrderItem.order_id == order_id)
            .order_by(PaymentOrderItem.id)
        ).all()
    )
