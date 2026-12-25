"""PayPal payments (#505): the config the frontend needs, and the parts of the
PayPal Orders API (v2) the backend uses.

The Orders API models mirror PayPal's JSON. They're plain Pydantic models, not
API schemas: nothing here is a table, and only `PayPalConfig` is returned by an
endpoint. Fields PayPal sends that aren't listed are ignored.
"""

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.base import APLGLBaseModel


class PayPalEnvironment(StrEnum):
    SANDBOX = "sandbox"
    LIVE = "live"


class PayPalConfig(APLGLBaseModel):
    """What the frontend needs to load PayPal's JavaScript SDK."""

    client_id: str
    environment: PayPalEnvironment
    currency: str


class PayPalModel(BaseModel):
    model_config = ConfigDict(extra="ignore")


class PayPalMoney(PayPalModel):
    currency_code: str
    value: str  # a decimal string, e.g. "40.00"


class PayPalAmountBreakdown(PayPalModel):
    item_total: PayPalMoney


class PayPalAmount(PayPalMoney):
    breakdown: PayPalAmountBreakdown | None = None


class PayPalItem(PayPalModel):
    name: str = Field(max_length=127)
    quantity: str = "1"
    unit_amount: PayPalMoney
    sku: str | None = Field(default=None, max_length=127)
    category: Literal["DIGITAL_GOODS", "PHYSICAL_GOODS", "DONATION"] | None = None


class PayPalPurchaseUnitRequest(PayPalModel):
    amount: PayPalAmount
    items: list[PayPalItem] = []
    description: str | None = Field(default=None, max_length=127)
    custom_id: str | None = Field(default=None, max_length=127)
    reference_id: str | None = Field(default=None, max_length=256)


class PayPalExperienceContext(PayPalModel):
    brand_name: str | None = None
    shipping_preference: Literal[
        "NO_SHIPPING", "GET_FROM_FILE", "SET_PROVIDED_ADDRESS"
    ] = "NO_SHIPPING"
    user_action: Literal["PAY_NOW", "CONTINUE"] = "PAY_NOW"


class PayPalWallet(PayPalModel):
    experience_context: PayPalExperienceContext


class PayPalPaymentSource(PayPalModel):
    paypal: PayPalWallet


class PayPalOrderRequest(PayPalModel):
    intent: Literal["CAPTURE"] = "CAPTURE"
    purchase_units: list[PayPalPurchaseUnitRequest] = Field(min_length=1)
    payment_source: PayPalPaymentSource | None = None


class PayPalCapture(PayPalModel):
    id: str
    status: str  # COMPLETED, PENDING, DECLINED, ...
    amount: PayPalMoney | None = None


class PayPalPayments(PayPalModel):
    captures: list[PayPalCapture] = []


class PayPalPurchaseUnit(PayPalModel):
    reference_id: str | None = None
    custom_id: str | None = None
    description: str | None = None
    amount: PayPalAmount | None = None
    payments: PayPalPayments | None = None


class PayPalName(PayPalModel):
    given_name: str | None = None
    surname: str | None = None


class PayPalPayer(PayPalModel):
    payer_id: str | None = None
    email_address: str | None = None
    name: PayPalName | None = None


class PayPalOrder(PayPalModel):
    id: str
    status: str  # CREATED, APPROVED, COMPLETED, VOIDED, ...
    purchase_units: list[PayPalPurchaseUnit] = []
    payer: PayPalPayer | None = None
    create_time: str | None = None
    update_time: str | None = None
