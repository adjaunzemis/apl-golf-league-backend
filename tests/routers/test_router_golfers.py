import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.models.golfer import Golfer, GolferAffiliation
from app.utilities.apl_handicap_system import APLHandicapSystem
from tests.scoring_records import ScoringRecord, days_ago


@pytest.mark.parametrize(
    "name, affiliation, email, phone",
    [
        ("Test Golfer", GolferAffiliation.APL_EMPLOYEE, "test@email.com", None),
        (
            "Test Golfer",
            GolferAffiliation.APL_EMPLOYEE,
            "test@email.com",
            "123-456-7890",
        ),
    ],
)
def test_create_golfer(
    client_unauthorized: TestClient,
    name: str,
    affiliation: GolferAffiliation,
    email: str,
    phone: str,
):
    response = client_unauthorized.post(
        "/golfers/",
        json={"name": name, "affiliation": affiliation, "email": email, "phone": phone},
    )
    assert response.status_code == status.HTTP_201_CREATED

    data = response.json()
    assert data["name"] == name
    assert data["affiliation"] == affiliation.label
    assert data["email"] == email
    assert data["phone"] == phone
    assert data["id"] is not None


@pytest.mark.parametrize(
    "name, affiliation, email, phone",
    [
        (
            "Test Golfer With Name Much Too Long",
            GolferAffiliation.APL_EMPLOYEE,
            "test@email.com",
            None,
        ),
        ("A", GolferAffiliation.APL_EMPLOYEE, "test@email.com", None),
        ("!nvalid CH@RS!", GolferAffiliation.APL_EMPLOYEE, "test@email.com", None),
        ("Missing Affiliation", None, "test@email.com", None),
        ("Missing Email", GolferAffiliation.APL_EMPLOYEE, None, None),
    ],
)
def test_create_golfer_invalid(
    client_unauthorized: TestClient,
    name: str,
    affiliation: GolferAffiliation,
    email: str,
    phone: str,
):
    response = client_unauthorized.post(
        "/golfers/",
        json={"name": name, "affiliation": affiliation, "email": email, "phone": phone},
    )
    assert response.status_code == status.HTTP_400_BAD_REQUEST


def test_create_golfer_incomplete(client_unauthorized: TestClient):
    response = client_unauthorized.post(
        "/golfers/", json={"affiliation": GolferAffiliation.NON_APL_EMPLOYEE}
    )
    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


@pytest.mark.parametrize(
    "name, affiliation",
    [
        ({"key": "value"}, GolferAffiliation.NON_APL_EMPLOYEE),
        ("Test Golfer", {"key": "value"}),
        ("Test Golfer", "BAD_AFFILIATION"),
    ],
)
def test_create_golfer_invalid_types(
    client_unauthorized: TestClient, name: str, affiliation: GolferAffiliation
):
    response = client_unauthorized.post(
        "/golfers/", json={"name": name, "affiliation": affiliation}
    )
    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


@pytest.mark.parametrize(
    "first_name, second_name",
    [
        ("Duplicate Golfer", "Duplicate Golfer"),
        ("Duplicate Golfer", "duplicate golfer"),
        ("Duplicate Golfer", "  DUPLICATE   GOLFER  "),
    ],
)
def test_create_golfer_duplicate_name(
    session: Session, client_unauthorized: TestClient, first_name: str, second_name: str
):
    # First golfer
    email1 = "first@example.com"
    affiliation = GolferAffiliation.APL_EMPLOYEE

    response = client_unauthorized.post(
        "/golfers/",
        json={"name": first_name, "affiliation": affiliation, "email": email1},
    )
    assert response.status_code == status.HTTP_201_CREATED

    # Attempt to create another with same (or similar normalized) name
    response = client_unauthorized.post(
        "/golfers/",
        json={
            "name": second_name,
            "affiliation": affiliation,
            "email": "second@example.com",
        },
    )
    assert response.status_code == status.HTTP_409_CONFLICT
    assert "already exists" in response.json()["detail"]


def test_read_golfers(session: Session, client_unauthorized: TestClient):
    golfers = [
        Golfer(name="Test Golfer A", affiliation=GolferAffiliation.NON_APL_EMPLOYEE),
        Golfer(name="Test Golfer B", affiliation=GolferAffiliation.APL_EMPLOYEE),
    ]
    for golfer in golfers:
        session.add(golfer)
    session.commit()

    response = client_unauthorized.get("/golfers/")
    assert response.status_code == status.HTTP_200_OK

    data = response.json()
    assert data["num_golfers"] == len(golfers)
    assert len(data["golfers"]) == len(golfers)
    for dIdx in range(len(data["golfers"])):
        assert data["golfers"][dIdx]["name"] == golfers[dIdx].name
        assert data["golfers"][dIdx]["affiliation"] == golfers[dIdx].affiliation.label
        assert data["golfers"][dIdx]["golfer_id"] == golfers[dIdx].id


def test_read_golfer(session: Session, client_unauthorized: TestClient):
    golfer = Golfer(
        name="Test Golfer A", affiliation=GolferAffiliation.NON_APL_EMPLOYEE
    )
    session.add(golfer)
    session.commit()

    response = client_unauthorized.get(f"/golfers/{golfer.id}")
    assert response.status_code == status.HTTP_200_OK

    data = response.json()
    assert data["name"] == golfer.name
    assert data["affiliation"] == golfer.affiliation.label
    assert data["golfer_id"] == golfer.id


def test_update_golfer(session: Session, client_admin: TestClient):
    golfer = Golfer(
        name="Test Golfer A", affiliation=GolferAffiliation.NON_APL_EMPLOYEE
    )
    session.add(golfer)
    session.commit()

    response = client_admin.patch(f"/golfers/{golfer.id}", json={"name": "New Golfer"})
    assert response.status_code == status.HTTP_200_OK

    data = response.json()
    assert data["name"] == "New Golfer"
    assert data["affiliation"] == golfer.affiliation.label
    assert data["id"] == golfer.id


def test_update_golfer_unauthorized(session: Session, client_unauthorized: TestClient):
    golfer = Golfer(
        name="Test Golfer A", affiliation=GolferAffiliation.NON_APL_EMPLOYEE
    )
    session.add(golfer)
    session.commit()

    response = client_unauthorized.patch(
        f"/golfers/{golfer.id}", json={"name": "New Golfer"}
    )
    assert response.status_code == status.HTTP_401_UNAUTHORIZED


def test_update_golfer_non_admin(session: Session, client_non_admin: TestClient):
    golfer = Golfer(
        name="Test Golfer A", affiliation=GolferAffiliation.NON_APL_EMPLOYEE
    )
    session.add(golfer)
    session.commit()

    response = client_non_admin.patch(
        f"/golfers/{golfer.id}", json={"name": "New Golfer"}
    )
    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert "User not authorized to update golfers" in response.json()["detail"]


def test_update_golfer_not_found(session: Session, client_admin: TestClient):
    response = client_admin.patch("/golfers/99999", json={"name": "New Golfer"})
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json()["detail"] == "Golfer not found"


@pytest.mark.parametrize(
    "invalid_name",
    [
        "A",
        "This Name Is Definitely Way Too Long For The Golfer Limit",
        "Invalid@Name!",
    ],
)
def test_update_golfer_invalid_name(
    session: Session, client_admin: TestClient, invalid_name: str
):
    golfer = Golfer(
        name="Test Golfer A", affiliation=GolferAffiliation.NON_APL_EMPLOYEE
    )
    session.add(golfer)
    session.commit()

    response = client_admin.patch(f"/golfers/{golfer.id}", json={"name": invalid_name})
    assert response.status_code == status.HTTP_400_BAD_REQUEST


def test_update_golfer_duplicate_name(session: Session, client_admin: TestClient):
    golfer1 = Golfer(name="Existing Golfer", affiliation=GolferAffiliation.APL_EMPLOYEE)
    golfer2 = Golfer(name="Another Golfer", affiliation=GolferAffiliation.APL_EMPLOYEE)
    session.add(golfer1)
    session.add(golfer2)
    session.commit()

    response = client_admin.patch(
        f"/golfers/{golfer2.id}", json={"name": "Existing Golfer"}
    )
    assert response.status_code == status.HTTP_409_CONFLICT
    assert "already exists" in response.json()["detail"]


def test_update_golfer_same_name_different_field(
    session: Session, client_admin: TestClient
):
    golfer = Golfer(
        name="Existing Golfer",
        affiliation=GolferAffiliation.APL_EMPLOYEE,
        email="old@example.com",
    )
    session.add(golfer)
    session.commit()

    response = client_admin.patch(
        f"/golfers/{golfer.id}",
        json={"name": "existing golfer", "email": "new@example.com"},
    )
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["name"] == "Existing Golfer"
    assert response.json()["email"] == "new@example.com"


def test_delete_golfer(session: Session, client_admin: TestClient):
    golfer = Golfer(
        name="Test Golfer A", affiliation=GolferAffiliation.NON_APL_EMPLOYEE
    )
    session.add(golfer)
    session.commit()

    response = client_admin.delete(f"/golfers/{golfer.id}")
    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert response.content == b""

    golfer_db = session.get(Golfer, golfer.id)
    assert golfer_db is None


def test_delete_golfer_unauthorized(session: Session, client_unauthorized: TestClient):
    golfer = Golfer(
        name="Test Golfer A", affiliation=GolferAffiliation.NON_APL_EMPLOYEE
    )
    session.add(golfer)
    session.commit()

    response = client_unauthorized.delete(f"/golfers/{golfer.id}")
    assert response.status_code == status.HTTP_401_UNAUTHORIZED


def test_delete_golfer_non_admin(session: Session, client_non_admin: TestClient):
    golfer = Golfer(
        name="Test Golfer A", affiliation=GolferAffiliation.NON_APL_EMPLOYEE
    )
    session.add(golfer)
    session.commit()

    response = client_non_admin.delete(f"/golfers/{golfer.id}")
    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert "User not authorized to delete golfers" in response.json()["detail"]


def test_delete_golfer_not_found(session: Session, client_admin: TestClient):
    response = client_admin.delete("/golfers/99999")
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json()["detail"] == "Golfer not found"


# --- Pinned before moving the golfer view into the golfers service (#302) --------


def test_golfer_view_handicap_data_and_member_since(
    session: Session, client_unauthorized: TestClient
):
    record = ScoringRecord(session)
    record.add_round(days_ago(30), 20.0)

    one = client_unauthorized.get(f"/golfers/{record.golfer.id}").json()
    assert one["member_since"] == days_ago(30).year
    assert one["handicap_index_data"]["active_handicap_index"] == (
        APLHandicapSystem().compute_handicap_index(record=[20.0])
    )
    assert len(one["handicap_index_data"]["active_rounds"]) == 1

    # The list leaves out each golfer's rounds
    (listed,) = client_unauthorized.get("/golfers/").json()["golfers"]
    assert listed["handicap_index_data"]["active_rounds"] == []
    assert (
        listed["handicap_index_data"]["active_handicap_index"]
        == (one["handicap_index_data"]["active_handicap_index"])
    )


def test_read_golfer_not_found_detail(client_unauthorized: TestClient):
    response = client_unauthorized.get("/golfers/99999")
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json() == {"detail": "Golfer not found"}
