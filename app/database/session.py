"""Database engine and session management.

Repository functions in `app.database` never commit. The caller that owns the
unit of work (a router, task or script) commits once at the end, so multi-step
operations succeed or fail together.
"""

from collections.abc import Generator
from functools import lru_cache

from sqlalchemy.future import Engine
from sqlmodel import Session, SQLModel, create_engine

from app.config import get_settings


@lru_cache()
def get_sql_db_uri() -> str:
    settings = get_settings()
    return (
        "postgresql://"
        f"{settings.apl_golf_league_api_database_user}:{settings.apl_golf_league_api_database_password}"
        f"@{settings.apl_golf_league_api_database_url}:{settings.apl_golf_league_api_database_port_internal}"
        f"/{settings.apl_golf_league_api_database_name}"
    )


@lru_cache()
def get_sql_db_engine() -> Engine:
    settings = get_settings()
    return create_engine(
        get_sql_db_uri(),
        connect_args={
            "options": f"-c search_path={settings.apl_golf_league_api_database_schema}"
        },
        echo=settings.apl_golf_league_api_database_echo,
    )


def create_sql_db_and_tables() -> None:
    SQLModel.metadata.create_all(get_sql_db_engine())


def get_sql_db_session() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a database session for one request."""
    with Session(get_sql_db_engine()) as session:
        yield session
