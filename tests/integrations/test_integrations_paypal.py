"""The PayPal client, against a fake PayPal served by httpx2.MockTransport."""

import base64
import json
import os
import uuid
from collections.abc import Callable

import httpx2
import pytest
from pydantic import SecretStr

from app.config import Settings
from app.exceptions import ServiceUnavailableError, UpstreamServiceError
from app.integrations import paypal
from app.integrations.paypal import PayPalClient, PayPalError
from app.models.paypal import (
    PayPalAmount,
    PayPalEnvironment,
    PayPalItem,
    PayPalMoney,
    PayPalOrderRequest,
    PayPalPurchaseUnitRequest,
)

ORDER = {
    "id": "5O190127TN364715T",
    "status": "CREATED",
    "purchase_units": [
        {
            "reference_id": "default",
            "amount": {"currency_code": "USD", "value": "40.00"},
        }
    ],
    "links": [{"rel": "approve", "href": "https://example.com"}],
}

CAPTURED_ORDER = {
    "id": "5O190127TN364715T",
    "status": "COMPLETED",
    "payer": {
        "payer_id": "QYR5Z8XDVJNXQ",
        "email_address": "payer@example.com",
        "name": {"given_name": "Pat", "surname": "Payer"},
    },
    "purchase_units": [
        {
            "reference_id": "default",
            "payments": {
                "captures": [
                    {
                        "id": "3C679366HH908993F",
                        "status": "COMPLETED",
                        "amount": {"currency_code": "USD", "value": "40.00"},
                    }
                ]
            },
        }
    ],
    "update_time": "2026-12-25T12:00:00Z",
}


class FakePayPal:
    """Answers the token endpoint and records every request. Each test sets
    `respond` for the Orders API calls."""

    def __init__(self):
        self.requests: list[httpx2.Request] = []
        self.tokens_issued = 0
        self.respond: Callable[[httpx2.Request], httpx2.Response] = lambda request: (
            httpx2.Response(200, json=ORDER)
        )
        self.token_response: httpx2.Response | None = None

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if request.url.path == "/v1/oauth2/token":
            if self.token_response is not None:
                return self.token_response
            self.tokens_issued += 1
            return httpx2.Response(
                200,
                json={
                    "access_token": f"token-{self.tokens_issued}",
                    "token_type": "Bearer",
                    "expires_in": 32400,
                },
            )
        return self.respond(request)

    def api_requests(self) -> list[httpx2.Request]:
        return [r for r in self.requests if r.url.path != "/v1/oauth2/token"]


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture()
def fake() -> FakePayPal:
    return FakePayPal()


@pytest.fixture()
def clock() -> Clock:
    return Clock()


@pytest.fixture()
def client(fake: FakePayPal, clock: Clock) -> PayPalClient:
    return PayPalClient(
        environment=PayPalEnvironment.SANDBOX,
        client_id="client-id",
        client_secret=SecretStr("client-secret"),
        transport=httpx2.MockTransport(fake),
        clock=clock,
    )


def order_request() -> PayPalOrderRequest:
    usd = PayPalMoney(currency_code="USD", value="40.00")
    return PayPalOrderRequest(
        purchase_units=[
            PayPalPurchaseUnitRequest(
                amount=PayPalAmount(currency_code="USD", value="40.00"),
                items=[PayPalItem(name="Flight dues 2026: Alice", unit_amount=usd)],
            )
        ]
    )


# --- Orders API ----------------------------------------------------------------


def test_create_order(client: PayPalClient, fake: FakePayPal):
    order = client.create_order(order_request(), request_id="create-1")

    assert order.id == ORDER["id"]
    assert order.status == "CREATED"
    assert order.purchase_units[0].amount.value == "40.00"
    (request,) = fake.api_requests()
    assert request.method == "POST"
    assert str(request.url) == "https://api-m.sandbox.paypal.com/v2/checkout/orders"
    assert request.headers["Authorization"] == "Bearer token-1"
    assert request.headers["PayPal-Request-Id"] == "create-1"
    assert request.headers["Prefer"] == "return=representation"
    body = json.loads(request.content)
    assert body["intent"] == "CAPTURE"
    assert body["purchase_units"][0]["items"][0] == {
        "name": "Flight dues 2026: Alice",
        "quantity": "1",
        "unit_amount": {"currency_code": "USD", "value": "40.00"},
    }


def test_capture_order(client: PayPalClient, fake: FakePayPal):
    fake.respond = lambda request: httpx2.Response(201, json=CAPTURED_ORDER)

    order = client.capture_order("5O190127TN364715T", request_id="capture-1")

    assert order.status == "COMPLETED"
    capture = order.purchase_units[0].payments.captures[0]
    assert (capture.id, capture.status, capture.amount.value) == (
        "3C679366HH908993F",
        "COMPLETED",
        "40.00",
    )
    assert order.payer.email_address == "payer@example.com"
    assert order.payer.name.given_name == "Pat"
    (request,) = fake.api_requests()
    assert request.url.path == "/v2/checkout/orders/5O190127TN364715T/capture"
    assert request.headers["PayPal-Request-Id"] == "capture-1"
    assert json.loads(request.content) == {}


def test_get_order(client: PayPalClient, fake: FakePayPal):
    fake.respond = lambda request: httpx2.Response(200, json=CAPTURED_ORDER)

    order = client.get_order("5O190127TN364715T")

    assert order.status == "COMPLETED"
    (request,) = fake.api_requests()
    assert request.method == "GET"
    assert request.url.path == "/v2/checkout/orders/5O190127TN364715T"
    assert "PayPal-Request-Id" not in request.headers


def test_live_environment_uses_live_api(fake: FakePayPal):
    client = PayPalClient(
        environment=PayPalEnvironment.LIVE,
        client_id="live-id",
        client_secret=SecretStr("live-secret"),
        transport=httpx2.MockTransport(fake),
    )

    client.get_order("ORDER")

    assert {r.url.host for r in fake.requests} == {"api-m.paypal.com"}


# --- Access token ----------------------------------------------------------------


def test_token_request_uses_client_credentials(client: PayPalClient, fake: FakePayPal):
    client.get_order("ORDER")

    token_request = fake.requests[0]
    assert token_request.url.path == "/v1/oauth2/token"
    assert token_request.content == b"grant_type=client_credentials"
    credentials = base64.b64encode(b"client-id:client-secret").decode()
    assert token_request.headers["Authorization"] == f"Basic {credentials}"


def test_token_is_reused_until_shortly_before_it_expires(
    client: PayPalClient, fake: FakePayPal, clock: Clock
):
    client.get_order("ORDER")
    clock.now += 32400 - paypal.TOKEN_EXPIRY_MARGIN_SECONDS - 1
    client.get_order("ORDER")
    assert fake.tokens_issued == 1

    clock.now += 1
    client.get_order("ORDER")

    assert fake.tokens_issued == 2
    assert fake.api_requests()[-1].headers["Authorization"] == "Bearer token-2"


def test_rejected_token_is_replaced_once(client: PayPalClient, fake: FakePayPal):
    def respond(request: httpx2.Request) -> httpx2.Response:
        if request.headers["Authorization"] == "Bearer token-1":
            return httpx2.Response(401, json={"name": "AUTHENTICATION_FAILURE"})
        return httpx2.Response(200, json=ORDER)

    fake.respond = respond

    order = client.get_order("ORDER")

    assert order.id == ORDER["id"]
    assert fake.tokens_issued == 2
    assert len(fake.api_requests()) == 2


def test_token_rejected_twice_is_an_error(client: PayPalClient, fake: FakePayPal):
    fake.respond = lambda request: httpx2.Response(
        401, json={"name": "AUTHENTICATION_FAILURE", "debug_id": "abc123"}
    )

    with pytest.raises(PayPalError) as error:
        client.get_order("ORDER")

    assert error.value.http_status == 401
    assert error.value.name == "AUTHENTICATION_FAILURE"
    assert fake.tokens_issued == 2


def test_wrong_credentials(client: PayPalClient, fake: FakePayPal):
    fake.token_response = httpx2.Response(
        401,
        json={
            "error": "invalid_client",
            "error_description": "Client Authentication failed",
        },
    )

    with pytest.raises(PayPalError) as error:
        client.get_order("ORDER")

    assert error.value.name == "invalid_client"
    assert error.value.status_code == 502
    assert "invalid_client" in error.value.detail
    assert fake.api_requests() == []


# --- Errors ----------------------------------------------------------------------


def test_orders_api_error_names_the_issue(client: PayPalClient, fake: FakePayPal):
    fake.respond = lambda request: httpx2.Response(
        422,
        json={
            "name": "UNPROCESSABLE_ENTITY",
            "message": "The requested action could not be performed.",
            "debug_id": "f8d1a7c9e2b3",
            "details": [
                {"issue": "ORDER_NOT_APPROVED", "description": "Payer hasn't approved"}
            ],
        },
    )

    with pytest.raises(PayPalError) as error:
        client.capture_order("ORDER", request_id="capture-1")

    assert isinstance(error.value, UpstreamServiceError)
    assert error.value.status_code == 502
    assert error.value.http_status == 422
    assert error.value.name == "UNPROCESSABLE_ENTITY"
    assert error.value.issues == ["ORDER_NOT_APPROVED"]
    assert error.value.debug_id == "f8d1a7c9e2b3"
    assert error.value.detail == (
        "PayPal couldn't process the request (ORDER_NOT_APPROVED). "
        "PayPal debug id: f8d1a7c9e2b3"
    )


def test_error_without_json_body(client: PayPalClient, fake: FakePayPal):
    fake.respond = lambda request: httpx2.Response(
        503, text="<html>down</html>", headers={"PayPal-Debug-Id": "hdr-debug"}
    )

    with pytest.raises(PayPalError) as error:
        client.get_order("ORDER")

    assert error.value.http_status == 503
    assert error.value.issues == []
    assert error.value.debug_id == "hdr-debug"
    assert error.value.detail == (
        "PayPal couldn't process the request (HTTP 503). PayPal debug id: hdr-debug"
    )


def test_error_with_non_object_json(client: PayPalClient, fake: FakePayPal):
    fake.respond = lambda request: httpx2.Response(500, json=["unexpected"])

    with pytest.raises(PayPalError) as error:
        client.get_order("ORDER")

    assert error.value.detail == "PayPal couldn't process the request (HTTP 500)"


def test_no_response_is_an_error(client: PayPalClient, fake: FakePayPal):
    def respond(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("timed out", request=request)

    fake.respond = respond

    with pytest.raises(PayPalError) as error:
        client.capture_order("ORDER", request_id="capture-1")

    assert error.value.http_status is None
    assert error.value.status_code == 502
    assert "didn't respond" in error.value.detail


def test_repr_hides_the_secret(client: PayPalClient):
    assert "client-secret" not in repr(client)
    assert "client-id" in repr(client)


# --- Settings ----------------------------------------------------------------------


def settings(**paypal_settings) -> Settings:
    defaults = {
        "paypal_environment": PayPalEnvironment.SANDBOX,
        "paypal_client_id": None,
        "paypal_client_secret": None,
        "paypal_currency": "USD",
    }
    return Settings.model_construct(**(defaults | paypal_settings))


def test_client_from_settings():
    client = paypal.client_from_settings(
        settings(
            paypal_environment=PayPalEnvironment.LIVE,
            paypal_client_id="live-id",
            paypal_client_secret=SecretStr("live-secret"),
            paypal_currency="CAD",
        )
    )

    assert client.environment == PayPalEnvironment.LIVE
    assert client.client_id == "live-id"
    assert client.currency == "CAD"


@pytest.mark.parametrize(
    "credentials",
    [
        {},
        {"paypal_client_id": "client-id"},
        {"paypal_client_secret": SecretStr("client-secret")},
        {"paypal_client_id": "", "paypal_client_secret": SecretStr("client-secret")},
        {"paypal_client_id": "client-id", "paypal_client_secret": SecretStr("")},
    ],
    ids=["neither", "no secret", "no client id", "empty id", "empty secret"],
)
def test_client_from_settings_needs_both_credentials(credentials):
    with pytest.raises(ServiceUnavailableError, match="aren't set up"):
        paypal.client_from_settings(settings(**credentials))


def test_settings_default_to_sandbox_without_credentials(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # ignore a local .env
    for key in list(os.environ):
        if key.startswith("PAYPAL_"):
            monkeypatch.delenv(key)
    required = {
        name: "1"
        for name, field in Settings.model_fields.items()
        if field.is_required()
    }

    loaded = Settings(**required)

    assert loaded.paypal_environment == PayPalEnvironment.SANDBOX
    assert loaded.paypal_client_id is None
    assert loaded.paypal_client_secret is None
    assert loaded.paypal_currency == "USD"


def test_settings_read_paypal_from_environment(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PAYPAL_ENVIRONMENT", "live")
    monkeypatch.setenv("PAYPAL_CLIENT_ID", "live-id")
    monkeypatch.setenv("PAYPAL_CLIENT_SECRET", "live-secret")
    required = {
        name: "1"
        for name, field in Settings.model_fields.items()
        if field.is_required()
    }

    loaded = Settings(**required)

    assert loaded.paypal_environment == PayPalEnvironment.LIVE
    assert loaded.paypal_client_id == "live-id"
    assert loaded.paypal_client_secret.get_secret_value() == "live-secret"
    assert "live-secret" not in repr(loaded)


# --- PayPal sandbox ------------------------------------------------------------------
# Runs only with sandbox credentials in the environment; CI has none.

SANDBOX_ID = os.environ.get("PAYPAL_SANDBOX_CLIENT_ID")
SANDBOX_SECRET = os.environ.get("PAYPAL_SANDBOX_CLIENT_SECRET")


@pytest.mark.skipif(
    not (SANDBOX_ID and SANDBOX_SECRET),
    reason="set PAYPAL_SANDBOX_CLIENT_ID and PAYPAL_SANDBOX_CLIENT_SECRET",
)
def test_sandbox_create_and_get_order():
    client = PayPalClient(
        environment=PayPalEnvironment.SANDBOX,
        client_id=SANDBOX_ID,
        client_secret=SecretStr(SANDBOX_SECRET),
    )

    created = client.create_order(order_request(), request_id=str(uuid.uuid4()))
    fetched = client.get_order(created.id)

    assert created.status == "CREATED"
    assert fetched.id == created.id
    assert fetched.purchase_units[0].amount.value == "40.00"
