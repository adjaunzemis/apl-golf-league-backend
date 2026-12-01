import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlmodel import Session, SQLModel, create_engine
from sqlmodel.pool import StaticPool

from app.api import app
from app.dependencies import get_current_user, get_sql_db_session
from app.models.user import User
from tests.league_fixture import league  # noqa: F401 (shared fixture)


@pytest.fixture(name="session")
def session_fixture():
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
