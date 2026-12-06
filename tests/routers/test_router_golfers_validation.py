"""Golfer name validation and registration rules, through the API (#302).

These pin the current behavior before it moves into app/services/golfers.py.
"""

import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.models.golfer import Golfer, GolferAffiliation

APL = GolferAffiliation.APL_EMPLOYEE.value


def golfer_json(name: str, **overrides) -> dict:
    return {"name": name, "affiliation": APL, "email": "golfer@example.com"} | overrides


def add_golfer(session: Session, name: str) -> Golfer:
    golfer = Golfer(name=name, affiliation=GolferAffiliation.APL_EMPLOYEE)
    session.add(golfer)
    session.commit()
    return golfer


def golfer_names(session: Session) -> list[str]:
    return sorted(g.name for g in session.exec(select(Golfer)).all())


@pytest.mark.parametrize(
    "body, detail",
    [
        (
            golfer_json("Al"),
            "Invalid golfer name, too short (min: 3 characters)",
        ),
        (
            golfer_json("A Name That Is Much Too Long"),
            "Invalid golfer name, too long (max: 25 characters)",
        ),
        (golfer_json("Bad@Name"), "Invalid characters in golfer name"),
        (
            golfer_json("No Affiliation", affiliation=None),
            "Invalid golfer registration, affiliation is required",
        ),
        (
            golfer_json("No Email", email=None),
            "Invalid golfer registration, email is required",
        ),
    ],
)
def test_create_golfer_rejected(
    session: Session, client_unauthorized: TestClient, body: dict, detail: str
):
    response = client_unauthorized.post("/golfers/", json=body)
    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json() == {"detail": detail}
    assert golfer_names(session) == []


@pytest.mark.parametrize(
    "name, stored",
    [
        ("abc", "Abc"),
        ("a name of 25 characters x", "A Name Of 25 Characters X"),
        ("mary-jane o'neil", "Mary-Jane O'Neil"),
        ("JOHN SMITH 2", "John Smith 2"),
    ],
)
def test_create_golfer_formats_name(
    session: Session, client_unauthorized: TestClient, name: str, stored: str
):
    response = client_unauthorized.post("/golfers/", json=golfer_json(name))
    assert response.status_code == status.HTTP_201_CREATED
    assert response.json()["name"] == stored

    session.rollback()
    assert golfer_names(session) == [stored]


def test_create_golfer_validates_name_before_other_fields(
    client_unauthorized: TestClient,
):
    response = client_unauthorized.post(
        "/golfers/", json=golfer_json("Al", affiliation=None, email=None)
    )
    assert response.json()["detail"].startswith("Invalid golfer name")


@pytest.mark.parametrize(
    "name",
    [
        "Jon Doe",  # 0.93 similar
        "Doe John",  # same words, another order
    ],
)
def test_create_golfer_similar_name_conflicts(
    session: Session, client_unauthorized: TestClient, name: str
):
    add_golfer(session, "John Doe")

    response = client_unauthorized.post("/golfers/", json=golfer_json(name))
    assert response.status_code == status.HTTP_409_CONFLICT
    assert response.json() == {
        "detail": "Invalid golfer registration, golfer with name "
        f"'{name}' already exists"
    }
    assert golfer_names(session) == ["John Doe"]


def test_create_golfer_somewhat_similar_name_allowed(
    session: Session, client_unauthorized: TestClient
):
    add_golfer(session, "John Doe")

    # 0.75 similar: below the 0.9 block threshold
    response = client_unauthorized.post("/golfers/", json=golfer_json("Jane Doe"))
    assert response.status_code == status.HTTP_201_CREATED
    assert golfer_names(session) == ["Jane Doe", "John Doe"]


def test_update_golfer_unknown_id_checked_before_name(client_admin: TestClient):
    response = client_admin.patch("/golfers/99999", json={"name": "Al"})
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json() == {"detail": "Golfer not found"}


@pytest.mark.parametrize(
    "name, detail",
    [
        ("Al", "Invalid golfer name, too short (min: 3 characters)"),
        ("Bad@Name", "Invalid characters in golfer name"),
    ],
)
def test_update_golfer_invalid_name_changes_nothing(
    session: Session, client_admin: TestClient, name: str, detail: str
):
    golfer = add_golfer(session, "John Doe")

    response = client_admin.patch(
        f"/golfers/{golfer.id}", json={"name": name, "email": "new@example.com"}
    )
    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json() == {"detail": detail}

    session.expire_all()
    assert session.get(Golfer, golfer.id).email is None


def test_update_golfer_similar_to_other_golfer_conflicts(
    session: Session, client_admin: TestClient
):
    add_golfer(session, "John Doe")
    golfer = add_golfer(session, "Jane Smith")

    response = client_admin.patch(f"/golfers/{golfer.id}", json={"name": "jon doe"})
    assert response.status_code == status.HTTP_409_CONFLICT
    assert response.json() == {
        "detail": "Invalid golfer registration, golfer with name "
        "'Jon Doe' already exists"
    }
    assert golfer_names(session) == ["Jane Smith", "John Doe"]


def test_update_golfer_formats_name_and_commits(
    session: Session, client_admin: TestClient
):
    golfer = add_golfer(session, "John Doe")

    response = client_admin.patch(f"/golfers/{golfer.id}", json={"name": "jon doe"})
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["name"] == "Jon Doe"

    session.rollback()
    assert golfer_names(session) == ["Jon Doe"]


def test_update_golfer_without_name_keeps_name(
    session: Session, client_admin: TestClient
):
    golfer = add_golfer(session, "john doe")  # stored before formatting existed

    response = client_admin.patch(f"/golfers/{golfer.id}", json={"phone": "555-0100"})
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["name"] == "john doe"
    assert response.json()["phone"] == "555-0100"


def test_delete_golfer_commits(session: Session, client_admin: TestClient):
    golfer = add_golfer(session, "John Doe")

    response = client_admin.delete(f"/golfers/{golfer.id}")
    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert response.content == b""

    session.rollback()
    assert golfer_names(session) == []
