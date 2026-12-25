"""A stand-in for the PayPal client in service and router tests (#505).

It records what the backend asked PayPal to do and answers like PayPal would.
Set `error` to make the next call fail. The real client's HTTP handling is
tested in tests/integrations/test_integrations_paypal.py.
"""

from app.integrations.paypal import PayPalError
from app.models.paypal import PayPalEnvironment, PayPalOrder, PayPalOrderRequest


class FakePayPalClient:
    environment = PayPalEnvironment.SANDBOX
    client_id = "fake-client-id"
    currency = "USD"

    def __init__(self):
        self.created: list[tuple[PayPalOrderRequest, str]] = []
        self.error: PayPalError | None = None

    def _fail_if_set(self) -> None:
        if self.error is not None:
            error, self.error = self.error, None
            raise error

    def create_order(
        self, order: PayPalOrderRequest, *, request_id: str
    ) -> PayPalOrder:
        self._fail_if_set()
        self.created.append((order, request_id))
        return PayPalOrder(
            id=f"FAKE-ORDER-{len(self.created)}",
            status="CREATED",
            purchase_units=[{"amount": order.purchase_units[0].amount.model_dump()}],
        )

    def last_order(self) -> PayPalOrderRequest:
        return self.created[-1][0]
