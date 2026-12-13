import pytest
from sqlmodel import Session

from app.database import divisions as db_divisions
from app.models.division import Division, DivisionCreate
from app.models.tee import TeeGender


def test_get_division(session: Session):
    division = Division(name="Middle", gender=TeeGender.MENS)
    session.add(division)
    session.commit()

    result = db_divisions.get_division(session, division.id)
    assert result is not None
    assert result.name == "Middle"


@pytest.mark.parametrize("gender", list(TeeGender))
def test_division_stores_gender(session: Session, gender):
    division = Division(name="Middle", gender=gender)
    session.add(division)
    session.commit()
    session.expire_all()  # read the stored value, not the object in the session

    assert db_divisions.get_division(session, division.id).gender == gender


def test_get_division_not_found(session: Session):
    assert db_divisions.get_division(session, 99999) is None


def test_upsert_division_creates(session: Session):
    result = db_divisions.upsert_division(
        session, DivisionCreate(name="Forward", gender=TeeGender.LADIES)
    )
    assert result is not None
    assert result.id is not None
    assert result.name == "Forward"
    assert result.gender == TeeGender.LADIES


def test_upsert_division_updates(base_records: Session, session: Session):
    division = Division(name="Middle", gender=TeeGender.MENS, primary_tee_id=1)
    session.add(division)
    session.commit()

    result = db_divisions.upsert_division(
        session,
        DivisionCreate(id=division.id, name="Back", gender=TeeGender.MENS),
    )
    assert result is not None
    assert result.id == division.id
    assert result.name == "Back"
    assert result.primary_tee_id == 1  # unset fields are left unchanged


def test_upsert_division_not_found(session: Session):
    result = db_divisions.upsert_division(
        session, DivisionCreate(id=99999, name="Back", gender=TeeGender.MENS)
    )
    assert result is None


def test_upsert_division_does_not_commit(session: Session):
    db_divisions.upsert_division(
        session, DivisionCreate(name="Forward", gender=TeeGender.LADIES)
    )
    session.rollback()
    assert session.get(Division, 1) is None
