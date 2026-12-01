from datetime import datetime, timedelta, timezone
from functools import lru_cache

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from fastapi_mail import ConnectionConfig
from jose import JWTError, jwt
from passlib.context import CryptContext
from pydantic import DirectoryPath, EmailStr
from sqlmodel import Session

from app.config import get_settings as get_settings
from app.database import users as db_users
from app.database.session import (
    create_sql_db_and_tables as create_sql_db_and_tables,
)
from app.database.session import get_sql_db_engine as get_sql_db_engine
from app.database.session import get_sql_db_session as get_sql_db_session
from app.database.session import get_sql_db_uri as get_sql_db_uri
from app.models.user import User


@lru_cache()
def get_email_config() -> ConnectionConfig:
    settings = get_settings()
    return ConnectionConfig(
        MAIL_USERNAME=settings.mail_username,
        MAIL_PASSWORD=settings.mail_password,
        MAIL_FROM=EmailStr(settings.mail_from_address),
        MAIL_FROM_NAME=settings.mail_from_name,
        MAIL_SERVER=settings.mail_server,
        MAIL_PORT=settings.mail_port,
        TEMPLATE_FOLDER=DirectoryPath("app/templates/"),
        MAIL_STARTTLS=True,
        MAIL_SSL_TLS=False,
    )


""" Authentication """
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="users/token")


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


async def get_current_user(
    *,
    session: Session = Depends(get_sql_db_session),
    token: str = Depends(oauth2_scheme),
):
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(
            token,
            get_settings().apl_golf_league_api_access_token_secret_key,
            algorithms=[get_settings().apl_golf_league_api_access_token_algorithm],
        )
        username: str = payload.get("sub")
        if username is None:
            raise credentials_exception
    except JWTError:
        raise credentials_exception
    user = get_user(session=session, username=username)
    if user is None:
        raise credentials_exception
    return user


async def get_current_active_user(current_user: User = Depends(get_current_user)):
    if current_user.disabled:
        raise HTTPException(status_code=400, detail="Inactive user")
    return current_user
