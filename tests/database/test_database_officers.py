import pytest
from sqlmodel import Session

from app.database import officers as db_officers
from app.models.officer import Committee, Officer, OfficerCreate, OfficerUpdate


@pytest.fixture()
def officers(session: Session) -> list[Officer]:
    officers = [
        Officer(name="Alice", year=2024, committee=Committee.EXECUTIVE, role="Chair"),
        Officer(name="Bob", year=2023, committee=Committee.RULES, role="Member"),
    ]
    session.add_all(officers)
    session.commit()
    return officers


def test_get_officers(session: Session, officers):
    assert {o.name for o in db_officers.get_officers(session)} == {"Alice", "Bob"}


def test_get_officers_for_year(session: Session, officers):
    assert [o.name for o in db_officers.get_officers(session, year=2023)] == ["Bob"]
    assert db_officers.get_officers(session, year=2000) == []


def test_get_officer(session: Session, officers):
    assert db_officers.get_officer(session, officers[0].id).name == "Alice"
    assert db_officers.get_officer(session, 99999) is None


def test_create_officer(session: Session):
    officer = db_officers.create_officer(
        session,
        OfficerCreate(
            name="Carol",
            year=2025,
            committee=Committee.LEAGUE,
            role="Treasurer",
            email=None,
            phone=None,
        ),
    )
    assert officer.id is not None
    assert officer.name == "Carol"


def test_update_officer(session: Session, officers):
    officer = db_officers.update_officer(
        session, officers[1].id, OfficerUpdate(role="Chair")
    )
    assert officer.role == "Chair"
    assert officer.name == "Bob"  # unset fields unchanged


def test_update_officer_not_found(session: Session):
    assert db_officers.update_officer(session, 99999, OfficerUpdate(role="X")) is None


def test_delete_officer(session: Session, officers):
    officer_id = officers[0].id
    assert db_officers.delete_officer(session, officer_id).name == "Alice"
    assert db_officers.get_officer(session, officer_id) is None


def test_delete_officer_not_found(session: Session):
    assert db_officers.delete_officer(session, 99999) is None


def test_writes_do_not_commit(session: Session, officers):
    db_officers.update_officer(session, officers[0].id, OfficerUpdate(role="Changed"))
    db_officers.delete_officer(session, officers[1].id)
    session.rollback()
    assert db_officers.get_officer(session, officers[0].id).role == "Chair"
    assert db_officers.get_officer(session, officers[1].id) is not None


def test_get_officers_with_role(session: Session, officers):
    assert [
        o.name for o in db_officers.get_officers_with_role(session, 2024, "Chair")
    ] == ["Alice"]
    assert db_officers.get_officers_with_role(session, 2023, "Chair") == []
