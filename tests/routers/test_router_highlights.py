from fastapi import status
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.models.highlight import Highlight
from app.models.user import User
from tests.league_fixture import League


def test_anyone_can_list_a_flights_highlights(
    highlights, league: League, client_unauthorized: TestClient
):
    response = client_unauthorized.get(
        "/highlights/", params={"flight_id": league.flight_id}
    )
    assert response.status_code == status.HTTP_200_OK
    body = response.json()
    assert [h["kind"] for h in body] == ["Kudos", "Eagle"]
    assert body[1]["details"] == {"hole": 3, "gross_score": 2, "par": 4}
    assert body[1]["source"] == "Auto"
    assert body[0]["flight_name"] == "Test Flight"


def test_list_with_a_limit(highlights, client_unauthorized: TestClient):
    response = client_unauthorized.get("/highlights/", params={"limit": 1})
    assert len(response.json()) == 1
    assert (
        client_unauthorized.get("/highlights/", params={"limit": 0}).status_code
        == status.HTTP_422_UNPROCESSABLE_CONTENT
    )


def test_hidden_highlights_are_for_officers(
    highlights, client_unauthorized: TestClient, client_non_admin: TestClient, client_as
):
    params = {"include_hidden": True}
    assert (
        client_unauthorized.get("/highlights/", params=params).status_code
        == status.HTTP_403_FORBIDDEN
    )
    assert (
        client_non_admin.get("/highlights/", params=params).status_code
        == status.HTTP_403_FORBIDDEN
    )
    editor = client_as(User(username="editor", edit_flights=True, disabled=False))
    assert editor.get("/highlights/", params=params).status_code == status.HTTP_200_OK


def test_create_highlight(
    league: League, seasons, session: Session, client_admin: TestClient
):
    response = client_admin.post(
        "/highlights/",
        json={"year": 2024, "flight_id": league.flight_id, "message": "Nice round"},
    )
    assert response.status_code == status.HTTP_201_CREATED
    created = response.json()
    assert created["kind"] == "Kudos"
    assert created["source"] == "Manual"
    session.rollback()
    assert session.get(Highlight, created["id"]) is not None


def test_flight_editor_writes_flight_highlights_only(
    league: League, seasons, client_as
):
    editor = client_as(User(username="editor", edit_flights=True, disabled=False))
    flight = editor.post(
        "/highlights/",
        json={"year": 2024, "flight_id": league.flight_id, "message": "Nice round"},
    )
    assert flight.status_code == status.HTTP_201_CREATED
    league_wide = editor.post("/highlights/", json={"year": 2024, "message": "Hi all"})
    assert league_wide.status_code == status.HTTP_403_FORBIDDEN


def test_create_highlight_needs_a_login(
    league: League, seasons, client_unauthorized: TestClient, client_non_admin
):
    body = {"year": 2024, "message": "Hi"}
    assert client_unauthorized.post("/highlights/", json=body).status_code in (
        status.HTTP_401_UNAUTHORIZED,
        status.HTTP_403_FORBIDDEN,
    )
    assert (
        client_non_admin.post("/highlights/", json=body).status_code
        == status.HTTP_403_FORBIDDEN
    )


def test_create_highlight_errors(league: League, seasons, client_admin: TestClient):
    unknown = client_admin.post(
        "/highlights/", json={"year": 2024, "golfer_id": -1, "message": "Hi"}
    )
    assert unknown.status_code == status.HTTP_404_NOT_FOUND
    assert unknown.json() == {"detail": "Golfer (id=-1) not found"}
    blank = client_admin.post("/highlights/", json={"year": 2024, "message": " "})
    assert blank.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


def test_hide_highlight(highlights, session: Session, client_admin: TestClient):
    eagle_id = highlights["eagle"].id
    response = client_admin.patch(f"/highlights/{eagle_id}", json={"hidden": True})
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["hidden"] is True
    session.rollback()
    assert session.get(Highlight, eagle_id).hidden


def test_update_highlight_checks_its_scope(highlights, client_as):
    editor = client_as(User(username="editor", edit_flights=True, disabled=False))
    league_wide = highlights["league_wide"].id
    assert (
        editor.patch(f"/highlights/{league_wide}", json={"hidden": True}).status_code
        == status.HTTP_403_FORBIDDEN
    )
    in_flight = highlights["kudos"].id
    assert (
        editor.patch(f"/highlights/{in_flight}", json={"hidden": True}).status_code
        == status.HTTP_200_OK
    )


def test_update_unknown_highlight(highlights, client_admin: TestClient):
    response = client_admin.patch("/highlights/-1", json={"hidden": True})
    assert response.status_code == status.HTTP_404_NOT_FOUND


def test_delete_highlight(highlights, session: Session, client_admin: TestClient):
    kudos_id = highlights["kudos"].id
    response = client_admin.delete(f"/highlights/{kudos_id}")
    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert response.content == b""
    session.rollback()
    assert session.get(Highlight, kudos_id) is None


def test_delete_automatic_highlight_conflicts(highlights, client_admin: TestClient):
    response = client_admin.delete(f"/highlights/{highlights['eagle'].id}")
    assert response.status_code == status.HTTP_409_CONFLICT


def test_delete_highlight_needs_rights(highlights, client_non_admin: TestClient):
    response = client_non_admin.delete(f"/highlights/{highlights['kudos'].id}")
    assert response.status_code == status.HTTP_403_FORBIDDEN


def test_regenerate_highlights(league: League, seasons, client_admin: TestClient):
    response = client_admin.post("/highlights/regenerate", params={"year": 2024})
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["created"] == 3


def test_regenerate_highlights_is_for_admins(
    league: League, seasons, client_as, client_admin: TestClient
):
    editor = client_as(User(username="editor", edit_flights=True, disabled=False))
    response = editor.post("/highlights/regenerate", params={"year": 2024})
    assert response.status_code == status.HTTP_403_FORBIDDEN


def test_regenerate_unknown_season(seasons, client_admin: TestClient):
    response = client_admin.post("/highlights/regenerate", params={"year": 1999})
    assert response.status_code == status.HTTP_404_NOT_FOUND
