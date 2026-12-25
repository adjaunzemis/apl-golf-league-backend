"""A stand-in for the PayPal client in service and router tests (#505).

It records what the backend asked PayPal to do and answers like PayPal would.
`fail(method, error)` makes the next call of that method raise. The real
client's HTTP handling is tested in tests/integrations/test_integrations_paypal.py.

For capture, `capture_status` is the status of the capture PayPal makes
(COMPLETED, PENDING, DECLINED) and `captured_value` overrides the amount
captured (default: the order's total). PayPal's view of each order is kept in
`remote_status`, which `get_order` reports.
"""

from app.integrations.paypal import PayPalError
from app.models.paypal import PayPalEnvironment, PayPalOrder, PayPalOrderRequest

PAYER = {
    "payer_id": "PAYER-1",
    "email_address": "pat.payer@example.com",
    "name": {"given_name": "Pat", "surname": "Payer"},
}


class FakePayPalClient:
    environment = PayPalEnvironment.SANDBOX
    client_id = "fake-client-id"
    currency = "USD"

    def __init__(self):
        self.created: list[tuple[PayPalOrderRequest, str]] = []
        self.captured: list[tuple[str, str]] = []
        self.orders: dict[str, PayPalOrderRequest] = {}
        self.remote_status: dict[str, str] = {}
        self.capture_status = "COMPLETED"
        self.captured_value: str | None = None
        self.captured_currency: str | None = None
        self.payer: dict | None = PAYER
        self._errors: dict[str, list[Exception]] = {}

    def fail(self, method: str, error: Exception) -> None:
        self._errors.setdefault(method, []).append(error)

    def _fail_if_set(self, method: str) -> None:
        if self._errors.get(method):
            raise self._errors[method].pop(0)

    # --- Orders API ---------------------------------------------------------------

    def create_order(
        self, order: PayPalOrderRequest, *, request_id: str
    ) -> PayPalOrder:
        self._fail_if_set("create_order")
        self.created.append((order, request_id))
        order_id = f"FAKE-ORDER-{len(self.created)}"
        self.orders[order_id] = order
        self.remote_status[order_id] = "CREATED"
        return PayPalOrder(
            id=order_id,
            status="CREATED",
            purchase_units=[{"amount": order.purchase_units[0].amount.model_dump()}],
        )

    def capture_order(self, order_id: str, *, request_id: str) -> PayPalOrder:
        self.captured.append((order_id, request_id))
        self._fail_if_set("capture_order")
        if self.remote_status.get(order_id) == "COMPLETED":
            raise PayPalError(
                "PayPal couldn't process the request (ORDER_ALREADY_CAPTURED)",
                http_status=422,
                name="UNPROCESSABLE_ENTITY",
                issues=["ORDER_ALREADY_CAPTURED"],
            )
        # The order completes even when its capture is pending or declined
        self.remote_status[order_id] = "COMPLETED"
        return self._order(order_id)

    def get_order(self, order_id: str) -> PayPalOrder:
        self._fail_if_set("get_order")
        return self._order(order_id)

    # --- Helpers --------------------------------------------------------------------

    def approve(self, order_id: str) -> None:
        """The payer approves the order in PayPal's window."""
        self.remote_status[order_id] = "APPROVED"

    def last_order(self) -> PayPalOrderRequest:
        return self.created[-1][0]

    def _order(self, order_id: str) -> PayPalOrder:
        status = self.remote_status.get(order_id, "CREATED")
        unit: dict = {"reference_id": "default"}
        if status == "COMPLETED":
            amount = self.orders[order_id].purchase_units[0].amount
            unit["payments"] = {
                "captures": [
                    {
                        "id": f"CAPTURE-{order_id}",
                        "status": self.capture_status,
                        "amount": {
                            "currency_code": self.captured_currency
                            or amount.currency_code,
                            "value": self.captured_value or amount.value,
                        },
                    }
                ]
            }
        return PayPalOrder(
            id=order_id,
            status=status,
            payer=self.payer if status == "COMPLETED" else None,
            purchase_units=[unit],
        )
