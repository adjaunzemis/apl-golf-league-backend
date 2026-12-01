import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event, text
from sqlmodel import Session, SQLModel, create_engine
from sqlmodel.pool import StaticPool

from app.api import app
from app.dependencies import get_current_user, get_sql_db_session
from app.models.user import User
from tests.league_fixture import league  # noqa: F401 (shared fixture)

# Set TEST_DATABASE_URL (e.g. postgresql+psycopg://user:password@localhost/test)
# to run the tests against PostgreSQL, as CI does. Without it, each test gets a
# fresh in-memory SQLite database. See #324.
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")

# Generated ids start here, above the fixed ids tests insert themselves
# (base_records uses 1, 2, ...), so the two never collide on PostgreSQL
FIRST_GENERATED_ID = 1000


@pytest.fixture(scope="session")
def postgres_engine():
    """A PostgreSQL schema built once per test run, when TEST_DATABASE_URL is set."""
    if not TEST_DATABASE_URL:
        yield None
        return
    engine = create_engine(TEST_DATABASE_URL)
    SQLModel.metadata.drop_all(engine)
    SQLModel.metadata.create_all(engine)
    restart_sequences(engine, FIRST_GENERATED_ID)
    yield engine
    SQLModel.metadata.drop_all(engine)
    engine.dispose()


def restart_sequences(engine: Engine, start: int) -> None:
    with engine.begin() as connection:
        sequences = connection.execute(
            text(
                "SELECT sequence_schema, sequence_name "
                "FROM information_schema.sequences"
            )
        ).all()
        for schema, name in sequences:
            connection.execute(
                text(f'ALTER SEQUENCE "{schema}"."{name}" RESTART WITH {start}')
            )


@pytest.fixture(name="session")
def session_fixture(postgres_engine):
    if postgres_engine is not None:
        yield from postgres_session(postgres_engine)
    else:
        yield from sqlite_session()


def postgres_session(engine: Engine):
    """Runs each test inside a transaction that is rolled back afterwards.

    The session works in a savepoint, so session.commit() and
    session.rollback() behave as usual inside the test: a commit check
    (commit, roll back, check the data is still there) still works.
    """
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


def sqlite_session():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )

    # SQLite doesn't enforce foreign keys unless asked; production (Postgres) does
    @event.listens_for(engine, "connect")
    def enable_foreign_keys(dbapi_connection, _):
        dbapi_connection.execute("PRAGMA foreign_keys=ON")

    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


@pytest.fixture(name="client_unauthorized")
def unauthorized_client_fixture(session: Session):
    def get_session_override():
        return session

    app.dependency_overrides[get_sql_db_session] = get_session_override
    client = TestClient(app)
    yield client
    app.dependency_overrides.clear()


@pytest.fixture(name="client_non_admin")
def non_admin_client_fixture(session: Session):
    def get_session_override():
        return session

    def get_current_user_override():
        return User(username="test_user", is_admin=False, disabled=False)

    app.dependency_overrides[get_sql_db_session] = get_session_override
    app.dependency_overrides[get_current_user] = get_current_user_override
    client = TestClient(app)
    yield client
    app.dependency_overrides.clear()


@pytest.fixture(name="client_admin")
def admin_client_fixture(session: Session):
    def get_session_override():
        return session

    def get_current_user_override():
        return User(username="test_user", is_admin=True, disabled=False)

    app.dependency_overrides[get_sql_db_session] = get_session_override
    app.dependency_overrides[get_current_user] = get_current_user_override
    client = TestClient(app)
    yield client
    app.dependency_overrides.clear()


@pytest.fixture()
def base_records(session: Session):
    """Parent rows with fixed ids (1, 2, ...) for tests that refer to them.

    Foreign keys are enforced, so rows like Substitute(flight_id=1, ...) need
    flight 1, golfer 1 and division 1 to exist.
    """
    from datetime import datetime, timezone

    from app.models.course import Course
    from app.models.division import Division
    from app.models.flight import Flight
    from app.models.golfer import Golfer, GolferAffiliation
    from app.models.team import Team
    from app.models.tee import Tee, TeeGender
    from app.models.tournament import Tournament
    from app.models.track import Track

    session.add(Course(id=1, name="Base Course", year=2024))
    session.flush()
    session.add(Track(id=1, name="Base Track", course_id=1))
    session.flush()
    session.add_all(
        [
            Tee(
                id=1,
                name="Base Tee 1",
                gender=TeeGender.MENS,
                rating=72.0,
                slope=113,
                track_id=1,
            ),
            Tee(
                id=2,
                name="Base Tee 2",
                gender=TeeGender.LADIES,
                rating=70.0,
                slope=110,
                track_id=1,
            ),
        ]
    )
    session.flush()
    session.add(
        Division(
            id=1,
            name="Base Division",
            gender=TeeGender.MENS,
            primary_tee_id=1,
            secondary_tee_id=2,
        )
    )
    session.flush()
    session.add_all(
        Golfer(
            id=n, name=f"Base Golfer {n}", affiliation=GolferAffiliation.APL_EMPLOYEE
        )
        for n in range(1, 6)
    )
    session.flush()
    dates = dict(
        signup_start_date=datetime(2024, 3, 1, tzinfo=timezone.utc),
        signup_stop_date=datetime(2024, 4, 1, tzinfo=timezone.utc),
        start_date=datetime(2024, 5, 1, tzinfo=timezone.utc),
    )
    session.flush()
    session.add_all(
        Flight(
            id=n,
            name=f"Base Flight {n}",
            year=2024,
            course_id=1,
            secretary="Sec",
            weeks=18,
            **dates,
        )
        for n in range(1, 4)
    )
    session.flush()
    session.add_all(
        Tournament(id=n, name=f"Base Tournament {n}", year=2024, course_id=1)
        for n in range(1, 4)
    )
    session.flush()
    session.add_all(Team(id=n, name=f"Base Team {n}") for n in range(1, 3))
    session.commit()
    return session
