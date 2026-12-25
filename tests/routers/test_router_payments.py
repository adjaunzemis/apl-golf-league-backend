import pytest
from fastapi import status
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlmodel import Session, select

from app import dependencies
from app.api import app
from app.config import Settings
from app.dependencies import get_current_user, get_paypal_client
from app.integrations.paypal import PayPalClient, PayPalError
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
from app.models.payment_order import PaymentOrder
from app.models.paypal import PayPalEnvironment
from app.models.tournament import Tournament
from app.models.user import User


@pytest.fixture()
def client_treasurer(client_admin: TestClient):
    """A client whose user may view and edit payments."""
    app.dependency_overrides[get_current_user] = lambda: User(
        username="treasurer", is_admin=False, disabled=False, edit_payments=True
    )
    return client_admin


@pytest.fixture()
def golfers(session: Session) -> list[Golfer]:
    golfers = [
        Golfer(
            name="Alice",
            affiliation=GolferAffiliation.APL_EMPLOYEE,
            email="alice@example.com",
        ),
        Golfer(name="Bob", affiliation=GolferAffiliation.APL_RETIREE),
    ]
    session.add_all(golfers)
    session.commit()
    return golfers


@pytest.fixture()
def dues(session: Session, golfers: list[Golfer]) -> LeagueDuesPayment:
    session.add_all(
        [
            LeagueDues(year=2024, type=LeagueDuesType.FLIGHT_DUES, amount=40.0),
            LeagueDues(
                year=2024, type=LeagueDuesType.TOURNAMENT_ONLY_DUES, amount=20.0
            ),
            LeagueDues(year=2023, type=LeagueDuesType.FLIGHT_DUES, amount=35.0),
        ]
    )
    payment = LeagueDuesPayment(
        golfer_id=golfers[0].id,
        year=2024,
        type=LeagueDuesType.FLIGHT_DUES,
        amount_due=40.0,
    )
    session.add(payment)
    session.commit()
    return payment


@pytest.fixture()
def tournament(session: Session) -> Tournament:
    course = Course(name="Course", year=2024)
    session.add(course)
    session.flush()
    tournament = Tournament(
        name="Tournament",
        course_id=course.id,
        year=2024,
        members_entry_fee=50.0,
        non_members_entry_fee=60.0,
    )
    session.add(tournament)
    session.commit()
    return tournament


@pytest.fixture()
def fee(
    session: Session, golfers: list[Golfer], tournament: Tournament
) -> TournamentEntryFeePayment:
    payment = TournamentEntryFeePayment(
        golfer_id=golfers[0].id,
        year=2024,
        tournament_id=tournament.id,
        type=TournamentEntryFeeType.MEMBER_FEE,
        amount_due=50.0,
    )
    session.add(payment)
    session.commit()
    return payment


def paypal_transaction(**kwargs) -> dict:
    return {
        "amount": 100.0,
        "description": "Dues",
        "resource_id": "PAYPAL-123",
        "update_time": "2024-04-01T12:00:00Z",
        "payer_name": "Alice",
        "payer_email": "alice@example.com",
        **kwargs,
    }


# --- League dues ---------------------------------------------------------------


def test_read_league_dues_amounts(dues, client_unauthorized: TestClient):
    response = client_unauthorized.get("/payments/dues/amounts", params={"year": 2024})
    assert response.status_code == status.HTTP_200_OK
    assert sorted(d["amount"] for d in response.json()) == [20.0, 40.0]


def test_read_league_dues_payment_info(dues, client_unauthorized: TestClient):
    response = client_unauthorized.get("/payments/dues/info", params={"year": 2024})
    assert response.status_code == status.HTTP_200_OK
    (info,) = response.json()
    assert info["id"] == dues.id
    assert info["golfer_name"] == "Alice"
    assert info["amount_due"] == 40.0
    assert info["is_paid"] is False
    assert "golfer_email" not in info


def test_read_league_dues_payment_data(dues, client_treasurer: TestClient):
    response = client_treasurer.get("/payments/dues/data", params={"year": 2024})
    assert response.status_code == status.HTTP_200_OK
    (data,) = response.json()
    assert data["golfer_name"] == "Alice"
    assert data["golfer_email"] == "alice@example.com"


def test_read_league_dues_payment_data_requires_permission(
    dues, client_admin: TestClient
):
    response = client_admin.get("/payments/dues/data", params={"year": 2024})
    assert response.status_code == status.HTTP_403_FORBIDDEN


def test_update_league_dues_payment(
    dues, session: Session, client_treasurer: TestClient
):
    response = client_treasurer.patch(
        f"/payments/dues/{dues.id}",
        json={"amount_paid": 40.0, "is_paid": True, "comment": "Cash"},
    )
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["is_paid"] is True

    session.rollback()  # committed changes survive a rollback
    payment = session.get(LeagueDuesPayment, dues.id)
    assert payment.is_paid
    assert payment.comment == "Cash"


def test_update_league_dues_payment_not_found(client_treasurer: TestClient):
    response = client_treasurer.patch("/payments/dues/99999", json={"is_paid": True})
    assert response.status_code == status.HTTP_404_NOT_FOUND


def test_update_league_dues_payment_requires_permission(dues, client_admin: TestClient):
    response = client_admin.patch(f"/payments/dues/{dues.id}", json={"is_paid": True})
    assert response.status_code == status.HTTP_403_FORBIDDEN


def test_post_league_dues_paypal_transaction(
    dues, golfers, session: Session, client_unauthorized: TestClient
):
    response = client_unauthorized.post(
        "/payments/dues",
        json=paypal_transaction(
            year=2024,
            items=[
                # Existing payment record
                {
                    "id": dues.id,
                    "golfer_id": golfers[0].id,
                    "type": LeagueDuesType.FLIGHT_DUES,
                },
                # New payment record
                {
                    "golfer_id": golfers[1].id,
                    "type": LeagueDuesType.TOURNAMENT_ONLY_DUES,
                },
            ],
        ),
    )
    assert response.status_code == status.HTTP_204_NO_CONTENT

    session.rollback()
    payments = {
        p.golfer_id: p
        for p in session.exec(
            select(LeagueDuesPayment).where(LeagueDuesPayment.year == 2024)
        ).all()
    }
    first, second = payments[golfers[0].id], payments[golfers[1].id]
    for payment in (first, second):
        assert payment.is_paid
        assert payment.amount_paid == payment.amount_due
        assert payment.method == PaymentMethod.PAYPAL
        assert "PAYPAL-123" in payment.comment
    assert second.amount_due == 20.0
    assert first.linked_payment_id is None
    assert second.linked_payment_id == first.id


def test_post_league_dues_paypal_transaction_keeps_earlier_items_on_error(
    dues, golfers, session: Session, client_unauthorized: TestClient
):
    # The second item has no dues amount configured for 2023 tournament-only
    # dues, so it fails. Items are committed one at a time, so the first item
    # stays recorded as paid.
    response = client_unauthorized.post(
        "/payments/dues",
        json=paypal_transaction(
            year=2023,
            items=[
                {"golfer_id": golfers[0].id, "type": LeagueDuesType.FLIGHT_DUES},
                {
                    "golfer_id": golfers[1].id,
                    "type": LeagueDuesType.TOURNAMENT_ONLY_DUES,
                },
            ],
        ),
    )
    assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR

    session.rollback()
    payments_2023 = session.exec(
        select(LeagueDuesPayment).where(LeagueDuesPayment.year == 2023)
    ).all()
    assert [(p.golfer_id, p.is_paid) for p in payments_2023] == [(golfers[0].id, True)]


# --- Tournament entry fees -----------------------------------------------------


def test_read_tournament_entry_fee_payment_info(
    fee, tournament, client_unauthorized: TestClient
):
    response = client_unauthorized.get(f"/payments/fees/info/{tournament.id}")
    assert response.status_code == status.HTTP_200_OK
    (info,) = response.json()
    assert info["id"] == fee.id
    assert info["golfer_name"] == "Alice"
    assert info["tournament_id"] == tournament.id
    assert info["amount_due"] == 50.0


def test_read_tournament_entry_fee_payment_data(
    fee, tournament, client_treasurer: TestClient
):
    response = client_treasurer.get(f"/payments/fees/data/{tournament.id}")
    assert response.status_code == status.HTTP_200_OK
    (data,) = response.json()
    assert data["golfer_email"] == "alice@example.com"


def test_read_tournament_entry_fee_payment_data_requires_permission(
    fee, tournament, client_admin: TestClient
):
    response = client_admin.get(f"/payments/fees/data/{tournament.id}")
    assert response.status_code == status.HTTP_403_FORBIDDEN


def test_update_tournament_entry_fee_payment(
    fee, session: Session, client_treasurer: TestClient
):
    response = client_treasurer.patch(
        f"/payments/fees/{fee.id}", json={"amount_paid": 50.0, "is_paid": True}
    )
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["is_paid"] is True

    session.rollback()
    assert session.get(TournamentEntryFeePayment, fee.id).is_paid


def test_update_tournament_entry_fee_payment_not_found(client_treasurer: TestClient):
    response = client_treasurer.patch("/payments/fees/99999", json={"is_paid": True})
    assert response.status_code == status.HTTP_404_NOT_FOUND


def test_post_tournament_entry_fee_paypal_transaction(
    fee, golfers, tournament, session: Session, client_unauthorized: TestClient
):
    response = client_unauthorized.post(
        "/payments/fees",
        json=paypal_transaction(
            year=2024,
            tournament_id=tournament.id,
            items=[
                {
                    "id": fee.id,
                    "golfer_id": golfers[0].id,
                    "type": TournamentEntryFeeType.MEMBER_FEE,
                },
                {
                    "golfer_id": golfers[1].id,
                    "type": TournamentEntryFeeType.NON_MEMBER_FEE,
                },
            ],
        ),
    )
    assert response.status_code == status.HTTP_204_NO_CONTENT

    session.rollback()
    payments = {
        p.golfer_id: p for p in session.exec(select(TournamentEntryFeePayment)).all()
    }
    first, second = payments[golfers[0].id], payments[golfers[1].id]
    assert first.is_paid and second.is_paid
    assert first.amount_due == 50.0
    assert second.amount_due == 60.0  # non-member fee
    assert second.method == PaymentMethod.PAYPAL
    assert second.linked_payment_id == first.id


def test_post_tournament_entry_fee_paypal_transaction_unknown_tournament(
    golfers, client_unauthorized: TestClient
):
    response = client_unauthorized.post(
        "/payments/fees",
        json=paypal_transaction(
            year=2024,
            tournament_id=99999,
            items=[
                {"golfer_id": golfers[0].id, "type": TournamentEntryFeeType.MEMBER_FEE}
            ],
        ),
    )
    assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR


# --- Pinned before moving payment logic into a service (#302) -------------------


@pytest.mark.parametrize("kind", ["dues", "fees"])
def test_update_payment_not_found_detail(client_treasurer: TestClient, kind: str):
    response = client_treasurer.patch(f"/payments/{kind}/99999", json={"is_paid": True})
    assert response.json() == {"detail": "Payment not found"}


def test_paypal_transaction_response_and_comment(
    dues, golfers, session: Session, client_unauthorized: TestClient
):
    response = client_unauthorized.post(
        "/payments/dues",
        json=paypal_transaction(
            year=2024,
            items=[{"id": dues.id, "golfer_id": golfers[0].id, "type": "FLIGHT_DUES"}],
        ),
    )
    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert response.content == b""

    session.rollback()
    session.expire_all()
    assert session.get(LeagueDuesPayment, dues.id).comment == (
        "Dues | PAYPAL-123 | 2024-04-01T12:00:00Z | Alice | alice@example.com"
    )


@pytest.mark.parametrize("kind", ["dues", "fees"])
def test_paypal_transaction_error_detail(
    golfers, tournament, client_unauthorized: TestClient, kind: str
):
    item_type = "FLIGHT_DUES" if kind == "dues" else "MEMBER_FEE"
    response = client_unauthorized.post(
        f"/payments/{kind}",
        json=paypal_transaction(
            year=1999,  # no dues amount configured
            tournament_id=99999,
            items=[{"golfer_id": golfers[0].id, "type": item_type}],
        ),
    )
    assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
    assert response.json() == {
        "detail": "Unexpected error processing PayPal transaction - "
        "please contact treasurer or webmaster!"
    }


def test_paypal_fee_for_existing_record_skips_tournament_lookup(
    fee, golfers, session: Session, client_unauthorized: TestClient
):
    # An item with an existing payment id is marked paid without looking up
    # the transaction's tournament
    response = client_unauthorized.post(
        "/payments/fees",
        json=paypal_transaction(
            year=2024,
            tournament_id=99999,
            items=[{"id": fee.id, "golfer_id": golfers[0].id, "type": "MEMBER_FEE"}],
        ),
    )
    assert response.status_code == status.HTTP_204_NO_CONTENT
    session.rollback()
    session.expire_all()
    assert session.get(TournamentEntryFeePayment, fee.id).is_paid


# --- PayPal config (#506) ------------------------------------------------------


@pytest.fixture()
def paypal_client():
    """A PayPal client the app uses instead of one built from the settings."""
    client = PayPalClient(
        environment=PayPalEnvironment.SANDBOX,
        client_id="sandbox-client-id",
        client_secret=SecretStr("sandbox-secret"),
    )
    app.dependency_overrides[get_paypal_client] = lambda: client
    yield client
    app.dependency_overrides.pop(get_paypal_client, None)


def test_read_paypal_config(paypal_client, client_unauthorized: TestClient):
    response = client_unauthorized.get("/payments/paypal/config")

    assert response.status_code == status.HTTP_200_OK
    assert response.json() == {
        "client_id": "sandbox-client-id",
        "environment": "sandbox",
        "currency": "USD",
    }
    assert "sandbox-secret" not in response.text


def test_read_paypal_config_not_set_up(monkeypatch, client_unauthorized: TestClient):
    monkeypatch.setattr(
        dependencies,
        "get_settings",
        lambda: Settings.model_construct(
            paypal_environment=PayPalEnvironment.SANDBOX,
            paypal_client_id=None,
            paypal_client_secret=None,
            paypal_currency="USD",
        ),
    )
    get_paypal_client.cache_clear()

    response = client_unauthorized.get("/payments/paypal/config")

    get_paypal_client.cache_clear()
    assert response.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
    assert response.json() == {"detail": "PayPal payments aren't set up on this server"}


def test_paypal_client_is_built_once(monkeypatch):
    monkeypatch.setattr(
        dependencies,
        "get_settings",
        lambda: Settings.model_construct(
            paypal_environment=PayPalEnvironment.LIVE,
            paypal_client_id="live-id",
            paypal_client_secret=SecretStr("live-secret"),
            paypal_currency="USD",
        ),
    )
    get_paypal_client.cache_clear()

    first = get_paypal_client()
    second = get_paypal_client()

    get_paypal_client.cache_clear()
    assert first is second
    assert first.environment == PayPalEnvironment.LIVE


# --- PayPal orders (#507) ------------------------------------------------------


def test_create_paypal_order_for_dues(
    dues, golfers, fake_paypal, client_unauthorized: TestClient, session: Session
):
    response = client_unauthorized.post(
        "/payments/paypal/orders",
        json={
            "kind": "LEAGUE_DUES",
            "year": 2024,
            "items": [
                {"golfer_id": golfers[0].id, "type": "FLIGHT_DUES"},
                {"golfer_id": golfers[1].id, "type": "Tournament-Only Dues"},
            ],
        },
    )

    assert response.status_code == status.HTTP_201_CREATED
    body = response.json()
    assert body["order_id"] == "FAKE-ORDER-1"
    assert body["amount"] == 60.0
    assert body["currency"] == "USD"
    assert body["status"] == "Created"
    assert [item["amount"] for item in body["items"]] == [40.0, 20.0]
    assert fake_paypal.last_order().purchase_units[0].amount.value == "60.00"

    # Committed
    session.rollback()
    order = session.exec(select(PaymentOrder)).one()
    assert order.paypal_order_id == "FAKE-ORDER-1"


def test_create_paypal_order_for_entry_fees(
    fee, golfers, tournament, fake_paypal, client_unauthorized: TestClient
):
    response = client_unauthorized.post(
        "/payments/paypal/orders",
        json={
            "kind": "TOURNAMENT_ENTRY_FEES",
            "tournament_id": tournament.id,
            "items": [{"golfer_id": golfers[0].id}],
        },
    )

    assert response.status_code == status.HTTP_201_CREATED
    assert response.json()["amount"] == 50.0
    assert response.json()["tournament_id"] == tournament.id


def test_create_paypal_order_ignores_amounts_sent(
    dues, golfers, fake_paypal, client_unauthorized: TestClient
):
    response = client_unauthorized.post(
        "/payments/paypal/orders",
        json={
            "kind": "LEAGUE_DUES",
            "year": 2024,
            "amount": 0.01,
            "items": [{"golfer_id": golfers[0].id, "type": "FLIGHT_DUES", "amount": 0}],
        },
    )

    assert response.status_code == status.HTTP_201_CREATED
    assert response.json()["amount"] == 40.0


def test_create_paypal_order_paid_is_409(
    dues, golfers, fake_paypal, client_unauthorized: TestClient, session: Session
):
    dues.is_paid = True
    session.add(dues)
    session.commit()

    response = client_unauthorized.post(
        "/payments/paypal/orders",
        json={
            "kind": "LEAGUE_DUES",
            "year": 2024,
            "items": [{"golfer_id": golfers[0].id, "type": "FLIGHT_DUES"}],
        },
    )

    assert response.status_code == status.HTTP_409_CONFLICT
    assert response.json() == {
        "detail": "Alice's flight dues for 2024 are already paid"
    }
    assert fake_paypal.created == []


def test_create_paypal_order_not_signed_up_is_400(
    dues, golfers, fake_paypal, client_unauthorized: TestClient
):
    response = client_unauthorized.post(
        "/payments/paypal/orders",
        json={
            "kind": "LEAGUE_DUES",
            "year": 2024,
            "items": [{"golfer_id": golfers[1].id, "type": "FLIGHT_DUES"}],
        },
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert "Bob isn't signed up for a flight in 2024" in response.json()["detail"]


@pytest.mark.parametrize(
    "body",
    [
        {"kind": "LEAGUE_DUES", "year": 2024, "items": []},
        {"kind": "LEAGUE_DUES", "items": [{"golfer_id": 1, "type": "FLIGHT_DUES"}]},
        {"kind": "LEAGUE_DUES", "year": 2024, "items": [{"golfer_id": 1}]},
        {"kind": "LEAGUE_DUES", "year": 2024, "items": [{"golfer_id": 1, "type": "X"}]},
        {"kind": "TOURNAMENT_ENTRY_FEES", "items": [{"golfer_id": 1}]},
        {"kind": "SOMETHING_ELSE", "year": 2024, "items": [{"golfer_id": 1}]},
        {"year": 2024, "items": [{"golfer_id": 1, "type": "FLIGHT_DUES"}]},
        {
            "kind": "LEAGUE_DUES",
            "year": 2024,
            "items": [{"golfer_id": i, "type": "FLIGHT_DUES"} for i in range(21)],
        },
    ],
    ids=[
        "no items",
        "no year",
        "no dues type",
        "unknown dues type",
        "no tournament",
        "unknown kind",
        "no kind",
        "too many items",
    ],
)
def test_create_paypal_order_malformed_is_422(
    body, fake_paypal, client_unauthorized: TestClient
):
    response = client_unauthorized.post("/payments/paypal/orders", json=body)

    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
    assert fake_paypal.created == []


def test_create_paypal_order_paypal_failure_is_502(
    dues, golfers, fake_paypal, client_unauthorized: TestClient, session: Session
):
    fake_paypal.fail(
        "create_order",
        PayPalError("PayPal couldn't process the request (INTERNAL_SERVER_ERROR)"),
    )

    response = client_unauthorized.post(
        "/payments/paypal/orders",
        json={
            "kind": "LEAGUE_DUES",
            "year": 2024,
            "items": [{"golfer_id": golfers[0].id, "type": "FLIGHT_DUES"}],
        },
    )

    assert response.status_code == status.HTTP_502_BAD_GATEWAY
    assert response.json() == {
        "detail": "PayPal couldn't process the request (INTERNAL_SERVER_ERROR)"
    }
    assert session.exec(select(PaymentOrder)).all() == []


# --- Capturing PayPal orders (#380) ----------------------------------------------


def create_dues_order(client: TestClient, golfer: Golfer) -> str:
    response = client.post(
        "/payments/paypal/orders",
        json={
            "kind": "LEAGUE_DUES",
            "year": 2024,
            "items": [{"golfer_id": golfer.id, "type": "FLIGHT_DUES"}],
        },
    )
    assert response.status_code == status.HTTP_201_CREATED
    return response.json()["order_id"]


def test_capture_paypal_order(
    dues, golfers, fake_paypal, client_unauthorized: TestClient, session: Session
):
    order_id = create_dues_order(client_unauthorized, golfers[0])
    fake_paypal.approve(order_id)

    response = client_unauthorized.post(f"/payments/paypal/orders/{order_id}/capture")

    assert response.status_code == status.HTTP_200_OK
    body = response.json()
    assert body["order_id"] == order_id
    assert body["status"] == "Recorded"
    assert body["captured_amount"] == 40.0
    # Committed
    session.rollback()
    session.expire_all()
    payment = session.get(LeagueDuesPayment, dues.id)
    assert payment.is_paid
    assert payment.method == PaymentMethod.PAYPAL


def test_capture_paypal_order_twice(
    dues, golfers, fake_paypal, client_unauthorized: TestClient
):
    order_id = create_dues_order(client_unauthorized, golfers[0])
    fake_paypal.approve(order_id)
    first = client_unauthorized.post(f"/payments/paypal/orders/{order_id}/capture")

    second = client_unauthorized.post(f"/payments/paypal/orders/{order_id}/capture")

    assert second.status_code == status.HTTP_200_OK
    assert second.json() == first.json()
    assert len(fake_paypal.captured) == 1


def test_capture_paypal_order_not_found(fake_paypal, client_unauthorized: TestClient):
    response = client_unauthorized.post("/payments/paypal/orders/NOPE/capture")

    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json() == {"detail": "Payment order NOPE not found"}


def test_capture_paypal_order_paid_since_is_409(
    dues, golfers, fake_paypal, client_unauthorized: TestClient, session: Session
):
    order_id = create_dues_order(client_unauthorized, golfers[0])
    fake_paypal.approve(order_id)
    dues.is_paid = True
    session.add(dues)
    session.commit()

    response = client_unauthorized.post(f"/payments/paypal/orders/{order_id}/capture")

    assert response.status_code == status.HTTP_409_CONFLICT
    assert response.json() == {
        "detail": "Alice's flight dues for 2024 are already paid. Nothing was charged."
    }
    assert fake_paypal.captured == []


def test_capture_paypal_order_declined_method_is_409(
    dues, golfers, fake_paypal, client_unauthorized: TestClient
):
    order_id = create_dues_order(client_unauthorized, golfers[0])
    fake_paypal.fail(
        "capture_order",
        PayPalError(
            "PayPal couldn't process the request (INSTRUMENT_DECLINED)",
            http_status=422,
            issues=["INSTRUMENT_DECLINED"],
        ),
    )

    response = client_unauthorized.post(f"/payments/paypal/orders/{order_id}/capture")

    assert response.status_code == status.HTTP_409_CONFLICT
    assert "INSTRUMENT_DECLINED" in response.json()["detail"]


def test_capture_paypal_order_paypal_unreachable_is_502(
    dues, golfers, fake_paypal, client_unauthorized: TestClient
):
    order_id = create_dues_order(client_unauthorized, golfers[0])
    fake_paypal.fail("capture_order", PayPalError("PayPal didn't respond."))
    fake_paypal.fail("get_order", PayPalError("PayPal didn't respond."))

    response = client_unauthorized.post(f"/payments/paypal/orders/{order_id}/capture")

    assert response.status_code == status.HTTP_502_BAD_GATEWAY
    assert (
        f"contact the treasurer with PayPal order id {order_id}"
        in (response.json()["detail"])
    )
