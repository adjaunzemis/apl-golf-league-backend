from datetime import datetime, timedelta, timezone
from functools import lru_cache

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from passlib.context import CryptContext
from sqlmodel import Session

from app.config import get_settings as get_settings
from app.database import users as db_users
from app.database.session import get_sql_db_engine as get_sql_db_engine
from app.database.session import get_sql_db_session as get_sql_db_session
from app.database.session import get_sql_db_uri as get_sql_db_uri
from app.integrations import paypal
from app.models.user import User

""" Authentication """
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="users/token")
# For endpoints that anyone may call, where a login grants more (#378)
oauth2_scheme_optional = OAuth2PasswordBearer(tokenUrl="users/token", auto_error=False)


def get_user(
    *, session: Session = Depends(get_sql_db_session), username: str
) -> User | None:
    return db_users.get_user_by_username(session, username)


def authenticate_user(
    *, session: Session = Depends(get_sql_db_session), username: str, password: str
):
    user = get_user(session=session, username=username)
    if not user:
        return False
    if not pwd_context.verify(password, user.hashed_password):
        return False
    return user


def change_user_password(
    *, session: Session = Depends(get_sql_db_session), username: str, password: str
):
    # TODO: check validity of new password

    user = db_users.update_user_password_hash(
        session, username, pwd_context.hash(password)
    )
    if not user:
        return False
    session.commit()
    session.refresh(user)
    return user


def create_access_token(*, data: dict):
    to_encode = data.copy()
    expire_time = datetime.now(timezone.utc) + timedelta(
        minutes=get_settings().apl_golf_league_api_access_token_expire_minutes
    )
    to_encode.update({"exp": expire_time})
    encoded_jwt = jwt.encode(
        to_encode,
        get_settings().apl_golf_league_api_access_token_secret_key,
        algorithm=get_settings().apl_golf_league_api_access_token_algorithm,
    )
    return encoded_jwt


def _get_user_from_token(session: Session, token: str) -> User | None:
    """The user the token was issued to, or None if it's invalid or expired."""
    try:
        payload = jwt.decode(
            token,
            get_settings().apl_golf_league_api_access_token_secret_key,
            algorithms=[get_settings().apl_golf_league_api_access_token_algorithm],
        )
    except jwt.InvalidTokenError:
        return None
    username: str | None = payload.get("sub")
    if username is None:
        return None
    return get_user(session=session, username=username)


def get_current_user(
    *,
    session: Session = Depends(get_sql_db_session),
    token: str = Depends(oauth2_scheme),
):
    user = _get_user_from_token(session, token)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def get_optional_current_user(
    *,
    session: Session = Depends(get_sql_db_session),
    token: str | None = Depends(oauth2_scheme_optional),
) -> User | None:
    """The logged-in, active user, or None for anyone else.

    An invalid or expired token, or a disabled user, counts as not logged in:
    the request still gets what anyone may do.
    """
    if token is None:
        return None
    user = _get_user_from_token(session, token)
    if user is None or user.disabled:
        return None
    return user


def get_current_active_user(current_user: User = Depends(get_current_user)):
    if current_user.disabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Inactive user"
        )
    return current_user


""" Outside services """


@lru_cache
def get_paypal_client() -> paypal.PayPalClient:
    """One client for the process, so its access token is reused (#505).

    Raises ServiceUnavailableError (503) while the PayPal credentials aren't
    set; that isn't cached, so setting them and restarting is enough.
    """
    return paypal.client_from_settings(get_settings())
