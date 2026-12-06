import pytest
from sqlmodel import Session, select

from app.exceptions import ConflictError, NotFoundError
from app.models.season import Season, SeasonCreate
from app.services import seasons as seasons_service


@pytest.fixture()
def seasons(session: Session) -> None:
    session.add_all([Season(year=2024, is_active=True), Season(year=2025)])
    session.commit()


def active_years(session: Session) -> list[int]:
    session.expire_all()
    return [s.year for s in session.exec(select(Season)).all() if s.is_active]


def test_create_season_commits(seasons, session: Session):
    seasons_service.create_season(session, SeasonCreate(year=2026))
    session.rollback()
    assert session.get(Season, 2026) is not None


def test_create_existing_season(seasons, session: Session):
    with pytest.raises(ConflictError, match="Season 2024 already exists"):
        seasons_service.create_season(session, SeasonCreate(year=2024))


def test_set_active_season_commits(seasons, session: Session):
    seasons_service.set_active_season(session, 2025)
    session.rollback()
    assert active_years(session) == [2025]


def test_set_unknown_active_season(seasons, session: Session):
    with pytest.raises(NotFoundError, match="Season not found"):
        seasons_service.set_active_season(session, 1999)


def test_delete_season_commits(seasons, session: Session):
    seasons_service.delete_season(session, 2025)
    session.rollback()
    assert session.get(Season, 2025) is None


def test_delete_unknown_season(seasons, session: Session):
    with pytest.raises(NotFoundError, match="Season not found"):
        seasons_service.delete_season(session, 1999)


def test_delete_active_season(seasons, session: Session):
    with pytest.raises(ConflictError, match="Season 2024 is active"):
        seasons_service.delete_season(session, 2024)
    session.rollback()
    assert session.get(Season, 2024) is not None
