"""Mail server settings for the emails the league sends."""

from functools import lru_cache

from fastapi_mail import ConnectionConfig
from pydantic import DirectoryPath

from app.config import get_settings


@lru_cache
def get_email_config() -> ConnectionConfig:
    settings = get_settings()
    return ConnectionConfig(
        MAIL_USERNAME=settings.mail_username,
        MAIL_PASSWORD=settings.mail_password,
        MAIL_FROM=settings.mail_from_address,
        MAIL_FROM_NAME=settings.mail_from_name,
        MAIL_SERVER=settings.mail_server,
        MAIL_PORT=settings.mail_port,
        TEMPLATE_FOLDER=DirectoryPath("app/templates/"),
        MAIL_STARTTLS=True,
        MAIL_SSL_TLS=False,
    )
