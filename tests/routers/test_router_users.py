"""Login, current user and password changes, end to end with real tokens.

These guard the password hashing (passlib/bcrypt) and JWT handling, so a
dependency upgrade that breaks them fails here. See #329.
"""

import pytest
from fastapi import status
from fastapi.testclient import TestClient
from jose import jwt
from sqlmodel import Session, select

from app.config import get_settings
from app.dependencies import pwd_context
from app.models.user import User

TEST_SETTINGS = {
    "APL_GOLF_LEAGUE_API_URL": "http://test",
    "APL_GOLF_LEAGUE_API_DATABASE_USER": "test",
    "APL_GOLF_LEAGUE_API_DATABASE_PASSWORD": "test",
    "APL_GOLF_LEAGUE_API_DATABASE_URL": "localhost",
    "APL_GOLF_LEAGUE_API_DATABASE_PORT_EXTERNAL": "5432",
    "APL_GOLF_LEAGUE_API_DATABASE_PORT_INTERNAL": "5432",
    "APL_GOLF_LEAGUE_API_DATABASE_NAME": "test",
    "APL_GOLF_LEAGUE_API_DATABASE_SCHEMA": "public",
    "APL_GOLF_LEAGUE_API_ACCESS_TOKEN_SECRET_KEY": "test-secret-key",
    "APL_GOLF_LEAGUE_API_ACCESS_TOKEN_ALGORITHM": "HS256",
    "APL_GOLF_LEAGUE_API_ACCESS_TOKEN_EXPIRE_MINUTES": "30",
    "MAIL_USERNAME": "test",
    "MAIL_PASSWORD": "test",
    "MAIL_FROM_ADDRESS": "test@example.com",
    "MAIL_FROM_NAME": "Test",
    "MAIL_SERVER": "localhost",
    "MAIL_PORT": "25",
}


@pytest.fixture(autouse=True)
def test_settings(monkeypatch, tmp_path):
    """Use fixed settings, so tokens can be issued and checked.

    Settings read `.env` from the working directory; run from an empty directory
    so a developer's local `.env` (which may hold other keys) isn't used.
    """
    monkeypatch.chdir(tmp_path)
    for key, value in TEST_SETTINGS.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    yield get_settings()
    get_settings.cache_clear()


@pytest.fixture()
def users(session: Session) -> dict[str, User]:
    users = {
        "alice": User(
            username="alice",
            name="Alice",
            hashed_password=pwd_context.hash("alice-password"),
            disabled=False,
            is_admin=False,
        ),
        "bob": User(
            username="bob",
            hashed_password=pwd_context.hash("bob-password"),
            disabled=False,
            is_admin=False,
        ),
        "admin": User(
            username="admin",
            hashed_password=pwd_context.hash("admin-password"),
            disabled=False,
            is_admin=True,
        ),
        "disabled": User(
            username="disabled",
            hashed_password=pwd_context.hash("disabled-password"),
            disabled=True,
            is_admin=False,
        ),
    }
    session.add_all(users.values())
    session.commit()
    return users


def login(client: TestClient, username: str, password: str):
    return client.post(
        "/users/token", data={"username": username, "password": password}
    )


def token_for(client: TestClient, username: str, password: str) -> dict[str, str]:
    response = login(client, username, password)
    assert response.status_code == status.HTTP_200_OK, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


# --- Login ---------------------------------------------------------------------


def test_login(users, client_unauthorized: TestClient, test_settings):
    response = login(client_unauthorized, "alice", "alice-password")
    assert response.status_code == status.HTTP_200_OK

    data = response.json()
    assert data["username"] == "alice"
    assert data["token_type"] == "bearer"
    assert data["access_token_expires_in"] == 30 * 60
    claims = jwt.decode(
        data["access_token"],
        test_settings.apl_golf_league_api_access_token_secret_key,
        algorithms=[test_settings.apl_golf_league_api_access_token_algorithm],
    )
    assert claims["sub"] == "alice"
    assert "exp" in claims


@pytest.mark.parametrize(
    "username, password",
    [("alice", "wrong-password"), ("nobody", "alice-password")],
)
def test_login_rejected(users, client_unauthorized: TestClient, username, password):
    response = login(client_unauthorized, username, password)
    assert response.status_code == status.HTTP_401_UNAUTHORIZED
    assert response.json()["detail"] == "Incorrect username or password"


# --- Current user --------------------------------------------------------------


def test_read_current_user(users, client_unauthorized: TestClient):
    headers = token_for(client_unauthorized, "alice", "alice-password")
    response = client_unauthorized.get("/users/me", headers=headers)
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["username"] == "alice"


def test_read_current_user_invalid_token(users, client_unauthorized: TestClient):
    response = client_unauthorized.get(
        "/users/me", headers={"Authorization": "Bearer not-a-token"}
    )
    assert response.status_code == status.HTTP_401_UNAUTHORIZED


def test_read_current_user_disabled(users, client_unauthorized: TestClient):
    headers = token_for(client_unauthorized, "disabled", "disabled-password")
    response = client_unauthorized.get("/users/me", headers=headers)
    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json()["detail"] == "Inactive user"


# --- Changing passwords --------------------------------------------------------


def change_password(client, headers, username, old_password, new_password):
    return client.post(
        "/users/change-password",
        headers=headers,
        data={
            "username": username,
            "password": old_password,
            "client_secret": new_password,
        },
    )


def test_change_own_password(users, session: Session, client_unauthorized):
    headers = token_for(client_unauthorized, "alice", "alice-password")
    response = change_password(
        client_unauthorized, headers, "alice", "alice-password", "new-password"
    )
    assert response.status_code == status.HTTP_200_OK

    session.rollback()  # committed changes survive a rollback
    assert login(client_unauthorized, "alice", "new-password").status_code == 200
    assert login(client_unauthorized, "alice", "alice-password").status_code == 401


def test_change_password_wrong_old_password(users, client_unauthorized):
    headers = token_for(client_unauthorized, "alice", "alice-password")
    response = change_password(
        client_unauthorized, headers, "alice", "wrong-password", "new-password"
    )
    assert response.status_code == status.HTTP_401_UNAUTHORIZED
    assert response.json()["detail"] == "Incorrect username or old password"


def test_change_other_users_password_not_allowed(users, client_unauthorized):
    headers = token_for(client_unauthorized, "alice", "alice-password")
    response = change_password(
        client_unauthorized, headers, "bob", "bob-password", "new-password"
    )
    assert response.status_code == status.HTTP_401_UNAUTHORIZED
    assert response.json()["detail"] == "Unauthorized password change"
    assert login(client_unauthorized, "bob", "bob-password").status_code == 200


def test_admin_changes_other_users_password(users, client_unauthorized):
    headers = token_for(client_unauthorized, "admin", "admin-password")
    response = change_password(
        client_unauthorized, headers, "bob", "bob-password", "new-password"
    )
    assert response.status_code == status.HTTP_200_OK
    assert login(client_unauthorized, "bob", "new-password").status_code == 200


def test_change_password_requires_login(users, client_unauthorized):
    response = change_password(
        client_unauthorized, {}, "alice", "alice-password", "new-password"
    )
    assert response.status_code == status.HTTP_401_UNAUTHORIZED


def test_stored_hashes_are_bcrypt(users, session: Session):
    user = session.exec(select(User).where(User.username == "alice")).one()
    assert user.hashed_password.startswith("$2b$")
