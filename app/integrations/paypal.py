"""PayPal REST API client: the Orders API (v2), for creating and capturing
orders server-side (#505).

The client gets an OAuth access token with the app's client id and secret and
reuses it until shortly before it expires. Every call that creates or changes
something sends a `PayPal-Request-Id`, so PayPal treats a retry with the same id
as the same request rather than a second payment.

PayPal's errors become `PayPalError` (502), carrying PayPal's error name, issue
codes and debug id, so callers can react to specific issues (for example an
order the payer hasn't approved) and the treasurer can quote the debug id.
"""

import threading
import time
from collections.abc import Callable
from typing import Any

import httpx2
from loguru import logger
from pydantic import SecretStr

from app.config import Settings
from app.exceptions import ServiceUnavailableError, UpstreamServiceError
from app.models.paypal import PayPalEnvironment, PayPalOrder, PayPalOrderRequest

API_BASE_URLS = {
    PayPalEnvironment.SANDBOX: "https://api-m.sandbox.paypal.com",
    PayPalEnvironment.LIVE: "https://api-m.paypal.com",
}

# Get a new token this long before the current one expires
TOKEN_EXPIRY_MARGIN_SECONDS = 60.0
TIMEOUT = httpx2.Timeout(15.0, connect=5.0)


class PayPalError(UpstreamServiceError):
    """PayPal refused a request or didn't answer."""

    def __init__(
        self,
        detail: str,
        *,
        http_status: int | None = None,
        name: str | None = None,
        issues: list[str] | None = None,
        debug_id: str | None = None,
    ):
        super().__init__(detail)
        self.http_status = http_status
        self.name = name
        self.issues = issues or []
        self.debug_id = debug_id


class PayPalClient:
    def __init__(
        self,
        *,
        environment: PayPalEnvironment,
        client_id: str,
        client_secret: SecretStr,
        currency: str = "USD",
        transport: httpx2.BaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.environment = environment
        self.client_id = client_id
        self.currency = currency
        self._client_secret = client_secret
        self._clock = clock
        self._http = httpx2.Client(
            base_url=API_BASE_URLS[environment], timeout=TIMEOUT, transport=transport
        )
        self._token: str | None = None
        self._token_expires_at = 0.0
        self._token_lock = threading.Lock()

    def __repr__(self) -> str:
        return f"PayPalClient(environment={self.environment.value!r}, client_id={self.client_id!r})"

    # --- Orders API -------------------------------------------------------------

    def create_order(
        self, order: PayPalOrderRequest, *, request_id: str
    ) -> PayPalOrder:
        response = self._request(
            "POST",
            "/v2/checkout/orders",
            json=order.model_dump(mode="json", exclude_none=True),
            request_id=request_id,
        )
        return PayPalOrder.model_validate(response)

    def capture_order(self, order_id: str, *, request_id: str) -> PayPalOrder:
        response = self._request(
            "POST", f"/v2/checkout/orders/{order_id}/capture", request_id=request_id
        )
        return PayPalOrder.model_validate(response)

    def get_order(self, order_id: str) -> PayPalOrder:
        return PayPalOrder.model_validate(
            self._request("GET", f"/v2/checkout/orders/{order_id}")
        )

    # --- Requests ---------------------------------------------------------------

    def _request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        """Sends an authorized request, getting a new token once if PayPal
        rejects the current one."""
        headers = {"Prefer": "return=representation"}
        if request_id is not None:
            headers["PayPal-Request-Id"] = request_id
        if method == "POST":
            # PayPal wants a JSON body on every POST, even capture's empty one
            json = json if json is not None else {}

        for attempt in range(2):
            token = self._access_token(refresh=attempt > 0)
            response = self._send(
                method,
                path,
                json=json,
                headers={**headers, "Authorization": f"Bearer {token}"},
            )
            if response.status_code != 401:
                break
        if response.is_error:
            raise self._error(method, path, response)
        return response.json()

    def _access_token(self, *, refresh: bool = False) -> str:
        with self._token_lock:
            if (
                not refresh
                and self._token is not None
                and self._clock() < self._token_expires_at
            ):
                return self._token
            response = self._send(
                "POST",
                "/v1/oauth2/token",
                data={"grant_type": "client_credentials"},
                auth=httpx2.BasicAuth(
                    self.client_id, self._client_secret.get_secret_value()
                ),
            )
            if response.is_error:
                raise self._error("POST", "/v1/oauth2/token", response)
            body = response.json()
            self._token = body["access_token"]
            self._token_expires_at = (
                self._clock() + float(body["expires_in"]) - TOKEN_EXPIRY_MARGIN_SECONDS
            )
            return self._token

    def _send(self, method: str, path: str, **kwargs: Any) -> httpx2.Response:
        try:
            return self._http.request(method, path, **kwargs)
        except httpx2.TransportError as e:
            logger.warning(f"PayPal {method} {path} failed: {e!r}")
            raise PayPalError(
                "PayPal didn't respond. Please try again in a few minutes."
            ) from e

    def _error(self, method: str, path: str, response: httpx2.Response) -> PayPalError:
        try:
            body = response.json()
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}
        # Orders API errors carry name, details[].issue and debug_id; OAuth
        # errors carry error and error_description
        name = body.get("name") or body.get("error")
        issues = [
            detail["issue"]
            for detail in body.get("details") or []
            if isinstance(detail, dict) and "issue" in detail
        ]
        debug_id = body.get("debug_id") or response.headers.get("PayPal-Debug-Id")
        logger.warning(
            f"PayPal {method} {path} returned {response.status_code}: "
            f"name={name} issues={issues} debug_id={debug_id} "
            f"message={body.get('message') or body.get('error_description')}"
        )
        reason = ", ".join(issues) or name or f"HTTP {response.status_code}"
        detail = f"PayPal couldn't process the request ({reason})"
        if debug_id:
            detail += f". PayPal debug id: {debug_id}"
        return PayPalError(
            detail,
            http_status=response.status_code,
            name=name,
            issues=issues,
            debug_id=debug_id,
        )


def client_from_settings(settings: Settings) -> PayPalClient:
    """Raises ServiceUnavailableError if the PayPal credentials aren't set."""
    secret = settings.paypal_client_secret
    if not settings.paypal_client_id or not secret or not secret.get_secret_value():
        raise ServiceUnavailableError("PayPal payments aren't set up on this server")
    return PayPalClient(
        environment=settings.paypal_environment,
        client_id=settings.paypal_client_id,
        client_secret=secret,
        currency=settings.paypal_currency,
    )
