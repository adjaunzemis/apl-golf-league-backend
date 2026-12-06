import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.models.officer import Committee, Officer


@pytest.fixture()
def officers(session: Session) -> list[Officer]:
    officers = [
        Officer(name="Alice", year=2024, committee=Committee.EXECUTIVE, role="Chair"),
        Officer(name="Bob", year=2024, committee=Committee.RULES, role="Member"),
        Officer(name="Carol", year=2023, committee=Committee.LEAGUE, role="Treasurer"),
    ]
    session.add_all(officers)
    session.commit()
    return officers


def test_read_officers(officers, client_unauthorized: TestClient):
    response = client_unauthorized.get("/officers/")
    assert response.status_code == status.HTTP_200_OK
    assert {o["name"] for o in response.json()} == {"Alice", "Bob", "Carol"}


def test_read_officers_for_year(officers, client_unauthorized: TestClient):
    response = client_unauthorized.get("/officers/", params={"year": 2024})
    assert response.status_code == status.HTTP_200_OK
    assert {o["name"] for o in response.json()} == {"Alice", "Bob"}


def test_read_officers_invalid_year(client_unauthorized: TestClient):
    response = client_unauthorized.get("/officers/", params={"year": 1999})
    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


def test_read_officer(officers, client_unauthorized: TestClient):
    response = client_unauthorized.get(f"/officers/{officers[0].id}")
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["name"] == "Alice"
    assert response.json()["committee"] == Committee.EXECUTIVE.label


def test_read_officer_not_found(client_unauthorized: TestClient):
    response = client_unauthorized.get("/officers/99999")
    assert response.status_code == status.HTTP_404_NOT_FOUND


def test_create_officer(session: Session, client_admin: TestClient):
    response = client_admin.post(
        "/officers/",
        json={
            "name": "Dana",
            "year": 2025,
            "committee": Committee.PUBLICITY,
            "role": "Lead",
            "email": None,
            "phone": None,
        },
    )
    assert response.status_code == status.HTTP_201_CREATED
    data = response.json()
    assert data["name"] == "Dana"
    assert data["id"] is not None

    session.rollback()  # committed changes survive a rollback
    assert session.get(Officer, data["id"]) is not None


def test_create_officer_unauthorized(client_unauthorized: TestClient):
    response = client_unauthorized.post(
        "/officers/",
        json={"name": "Dana", "year": 2025, "committee": Committee.PUBLICITY},
    )
    assert response.status_code == status.HTTP_401_UNAUTHORIZED


def test_update_officer(officers, session: Session, client_admin: TestClient):
    officer_id = officers[1].id
    response = client_admin.patch(f"/officers/{officer_id}", json={"role": "Chair"})
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["role"] == "Chair"
    assert response.json()["name"] == "Bob"

    session.rollback()
    assert session.get(Officer, officer_id).role == "Chair"


def test_update_officer_not_found(client_admin: TestClient):
    response = client_admin.patch("/officers/99999", json={"role": "Chair"})
    assert response.status_code == status.HTTP_404_NOT_FOUND


def test_delete_officer(officers, session: Session, client_admin: TestClient):
    officer_id = officers[2].id
    response = client_admin.delete(f"/officers/{officer_id}")
    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert response.content == b""
    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert response.content == b""

    session.rollback()
    assert session.get(Officer, officer_id) is None


def test_delete_officer_not_found(client_admin: TestClient):
    response = client_admin.delete("/officers/99999")
    assert response.status_code == status.HTTP_404_NOT_FOUND
