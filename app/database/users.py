from sqlmodel import Session, select

from app.models.user import User


def get_user_by_username(session: Session, username: str) -> User | None:
    return session.exec(select(User).where(User.username == username)).one_or_none()


def update_user_password_hash(
    session: Session, username: str, hashed_password: str
) -> User | None:
    user_db = get_user_by_username(session, username)
    if user_db is None:
        return None
    user_db.hashed_password = hashed_password
    session.add(user_db)
    session.flush()
    session.refresh(user_db)
    return user_db
