from sqlmodel import Session

from app.models.division import Division, DivisionCreate


def get_division(session: Session, division_id: int) -> Division | None:
    return session.get(Division, division_id)


def upsert_division(session: Session, division_data: DivisionCreate) -> Division | None:
    """Creates a division, or updates it if `division_data.id` is set.

    Returns None if an id is given but no such division exists.
    """
    if division_data.id is None:
        division_db = Division.model_validate(division_data)
    else:
        division_db = get_division(session, division_data.id)
        if division_db is None:
            return None
        for key, value in division_data.model_dump(exclude_unset=True).items():
            setattr(division_db, key, value)
    session.add(division_db)
    session.flush()
    session.refresh(division_db)
    return division_db
