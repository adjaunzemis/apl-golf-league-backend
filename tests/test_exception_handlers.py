"""Domain errors become HTTP responses through the global handler (#302)."""

from collections.abc import Iterator

import pytest
from fastapi import FastAPI, status
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.database import session as db_session
from app.exception_handlers import register_exception_handlers
from app.exceptions import (
    AppError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ServiceUnavailableError,
    UpstreamServiceError,
    ValidationError,
)
from app.models.season import Season


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/raise/{kind}")
    def raise_error(kind: str):
        errors = {
            "not-found": NotFoundError("Track (id=5) not found"),
            "validation": ValidationError("Week must be between 1 and 18"),
            "conflict": ConflictError("Team name already taken"),
            "forbidden": ForbiddenError("Sign-up for flight 'A (2024)' is closed"),
            "upstream": UpstreamServiceError("PayPal didn't respond"),
            "unavailable": ServiceUnavailableError("PayPal isn't set up"),
            "other": RuntimeError("unexpected"),
        }
        raise errors[kind]

    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


@pytest.mark.parametrize(
    "kind, status_code, detail",
    [
        ("not-found", status.HTTP_404_NOT_FOUND, "Track (id=5) not found"),
        ("validation", status.HTTP_400_BAD_REQUEST, "Week must be between 1 and 18"),
        ("conflict", status.HTTP_409_CONFLICT, "Team name already taken"),
        (
            "forbidden",
            status.HTTP_403_FORBIDDEN,
            "Sign-up for flight 'A (2024)' is closed",
        ),
        ("upstream", status.HTTP_502_BAD_GATEWAY, "PayPal didn't respond"),
        ("unavailable", status.HTTP_503_SERVICE_UNAVAILABLE, "PayPal isn't set up"),
    ],
)
def test_domain_errors_map_to_status_and_detail(client, kind, status_code, detail):
    response = client.get(f"/raise/{kind}")

    assert response.status_code == status_code
    # Same body as HTTPException
    assert response.json() == {"detail": detail}


def test_other_errors_are_not_handled(client):
    assert client.get("/raise/other").status_code == 500


def test_domain_errors_are_also_builtin_errors():
    # Existing `except LookupError` / `except ValueError` code keeps working
    assert issubclass(NotFoundError, LookupError)
    assert issubclass(ValidationError, ValueError)
    assert all(
        issubclass(e, AppError)
        for e in (
            NotFoundError,
            ValidationError,
            ConflictError,
            ForbiddenError,
            UpstreamServiceError,
            ServiceUnavailableError,
        )
    )


def test_request_session_discards_uncommitted_changes_on_error(monkeypatch):
    # The handler turns the error into a response, so no router rolls back.
    # The request's session must discard the uncommitted changes itself.
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(db_session, "get_sql_db_engine", lambda: engine)

    request_session = db_session.get_sql_db_session()
    session = next(request_session)
    session.add(Season(year=2024, is_active=True))
    session.flush()
    with pytest.raises(NotFoundError):
        request_session.throw(NotFoundError("Division (id=9) not found"))

    with Session(engine) as check:
        assert check.exec(select(Season)).all() == []
