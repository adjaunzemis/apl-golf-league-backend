import pytest
from sqlmodel import Session

from app.database import users as db_users
from app.models.user import User


@pytest.fixture()
def session_with_user(session: Session):
    session.add(User(username="test_user", hashed_password="old_hash"))
    session.commit()
    yield session


def test_get_user_by_username(session_with_user: Session):
    user = db_users.get_user_by_username(session_with_user, "test_user")
    assert user is not None
    assert user.username == "test_user"


def test_get_user_by_username_not_found(session_with_user: Session):
    assert db_users.get_user_by_username(session_with_user, "missing") is None


def test_update_user_password_hash(session_with_user: Session):
    user = db_users.update_user_password_hash(
        session_with_user, "test_user", "new_hash"
    )
    assert user is not None
    assert user.hashed_password == "new_hash"


def test_update_user_password_hash_not_found(session_with_user: Session):
    assert (
        db_users.update_user_password_hash(session_with_user, "missing", "new_hash")
        is None
    )


def test_update_user_password_hash_does_not_commit(session_with_user: Session):
    db_users.update_user_password_hash(session_with_user, "test_user", "new_hash")
    session_with_user.rollback()
    user = db_users.get_user_by_username(session_with_user, "test_user")
    assert user.hashed_password == "old_hash"
