import os
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event, func, select, text
from sqlmodel import Session, SQLModel, create_engine
from sqlmodel.pool import StaticPool

from app.api import app
from app.dependencies import (
    get_current_user,
    get_optional_current_user,
    get_sql_db_session,
)
from app.models.user import User
from tests.league_fixture import league  # noqa: F401 (shared fixture)

# Set TEST_DATABASE_URL (e.g. postgresql+psycopg://user:password@localhost/test)
# to run the tests against PostgreSQL, as CI does. Without it, each test gets a
# fresh in-memory SQLite database. See #324.
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")


@pytest.fixture(scope="session")
def postgres_engine():
    """A PostgreSQL schema built once per test run, when TEST_DATABASE_URL is set."""
    if not TEST_DATABASE_URL:
        yield None
        return
    engine = create_engine(TEST_DATABASE_URL)
    SQLModel.metadata.drop_all(engine)
    SQLModel.metadata.create_all(engine)
    yield engine
    SQLModel.metadata.drop_all(engine)
    engine.dispose()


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

    Sequences aren't rolled back, so generated ids keep growing across tests:
    tests use the ids of the records they create, never assumed numbers (#351).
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

    # Each table's generated ids start at its own offset (1001, 2001, ...), so a
    # test that assumes ids 1, 2, ... or mixes up two tables' ids fails here
    # too, not only on PostgreSQL (#351). Ids given explicitly still work.
    for table in SQLModel.metadata.sorted_tables:
        table.dialect_options["sqlite"]["autoincrement"] = True
    SQLModel.metadata.create_all(engine)
    with engine.begin() as connection:
        for n, table in enumerate(SQLModel.metadata.sorted_tables, start=1):
            if table.autoincrement_column is not None:
                connection.execute(
                    text(
                        "INSERT INTO sqlite_sequence (name, seq) VALUES (:name, :seq)"
                    ),
                    {"name": table.name, "seq": 1000 * n},
                )
    with Session(engine) as session:
        yield session


@asynccontextmanager
async def _no_lifespan(_app: FastAPI) -> AsyncIterator[None]:
    yield


@pytest.fixture(scope="session")
def _test_clients() -> Iterator[tuple[TestClient, TestClient]]:
    """Two clients shared by the whole run: one raises server errors, the other
    returns them as 500 responses.

    Entering a TestClient starts one event loop (portal) for all its requests.
    Without it, Starlette starts one per request, and on Windows that socket
    churn intermittently fails with WinError 10055 (#357). The app's lifespan,
    which creates tables on the configured database, is replaced with a no-op:
    tests get their database through the session override.
    """
    original_lifespan = app.router.lifespan_context
    app.router.lifespan_context = _no_lifespan
    try:
        with (
            TestClient(app) as client,
            TestClient(app, raise_server_exceptions=False) as server_error_client,
        ):
            yield client, server_error_client
    finally:
        app.router.lifespan_context = original_lifespan


def _client_for(
    clients: tuple[TestClient, TestClient],
    session: Session,
    user: User | None,
    raise_server_exceptions: bool = True,
) -> Iterator[TestClient]:
    """Points the app at the test session (and user) for one test."""
    client = clients[0] if raise_server_exceptions else clients[1]
    client.cookies.clear()
    app.dependency_overrides[get_sql_db_session] = lambda: session
    if user is not None:
        app.dependency_overrides[get_current_user] = lambda: user
        app.dependency_overrides[get_optional_current_user] = lambda: user
    yield client
    app.dependency_overrides.clear()


@pytest.fixture(name="client_unauthorized")
def unauthorized_client_fixture(session: Session, _test_clients):
    yield from _client_for(_test_clients, session, user=None)


@pytest.fixture(name="client_non_admin")
def non_admin_client_fixture(session: Session, _test_clients):
    yield from _client_for(
        _test_clients,
        session,
        User(username="test_user", is_admin=False, disabled=False),
    )


@pytest.fixture(name="client_admin")
def admin_client_fixture(session: Session, _test_clients):
    yield from _client_for(
        _test_clients,
        session,
        User(username="test_user", is_admin=True, disabled=False),
    )


@pytest.fixture()
def server_error_client(client_admin, _test_clients) -> TestClient:
    """Like client_admin, but returns server errors as 500 responses."""
    return _test_clients[1]


@pytest.fixture()
def client_as(session: Session, _test_clients):
    """Makes a client for a given user: `client_as(User(...))`."""
    clients = []

    def make(user: User) -> TestClient:
        clients.append(_client_for(_test_clients, session, user))
        return next(clients[-1])

    yield make
    for client in clients:
        next(client, None)


def set_signup_window(session: Session, *records, open_now: bool) -> None:
    """Moves the flights' or tournaments' sign-up window around now (open) or
    into the past (closed)."""
    now = datetime.now(timezone.utc)
    for record in records:
        if open_now:
            record.signup_start_date = now - timedelta(days=1)
            record.signup_stop_date = now + timedelta(days=1)
        else:
            record.signup_start_date = now - timedelta(days=10)
            record.signup_stop_date = now - timedelta(days=5)
        session.add(record)
    session.commit()


@pytest.fixture()
def open_signup(league, session: Session) -> None:  # noqa: F811
    """Opens sign-up for every flight and tournament, so anyone may sign up a
    team (#378). The league fixture's windows are in the past."""
    from app.models.flight import Flight
    from app.models.tournament import Tournament

    set_signup_window(
        session,
        *session.scalars(select(Flight)).all(),
        *session.scalars(select(Tournament)).all(),
        open_now=True,
    )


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
    session.flush()
    move_sequences_past_ids(
        session, [Course, Track, Tee, Division, Golfer, Flight, Tournament, Team]
    )
    session.commit()
    return session


def move_sequences_past_ids(session: Session, models: list[type[SQLModel]]) -> None:
    """On PostgreSQL, moves each table's id sequence past the ids written by hand.

    A sequence ignores ids given explicitly, so the next generated id would be
    one of them.
    """
    if session.get_bind().dialect.name != "postgresql":
        return
    for model in models:
        table = model.__table__
        session.execute(
            select(
                func.setval(
                    func.pg_get_serial_sequence(table.name, table.c.id.name),
                    select(func.max(table.c.id)).scalar_subquery(),
                )
            )
        )
