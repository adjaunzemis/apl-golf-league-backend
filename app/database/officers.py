from sqlmodel import Session, select

from app.models.officer import Officer, OfficerCreate, OfficerUpdate


def get_officers(session: Session, year: int | None = None) -> list[Officer]:
    query = select(Officer)
    if year:
        query = query.where(Officer.year == year)
    return list(session.exec(query).all())


def get_officer(session: Session, officer_id: int) -> Officer | None:
    return session.get(Officer, officer_id)


def create_officer(session: Session, officer: OfficerCreate) -> Officer:
    officer_db = Officer.model_validate(officer)
    session.add(officer_db)
    session.flush()
    session.refresh(officer_db)
    return officer_db


def update_officer(
    session: Session, officer_id: int, officer: OfficerUpdate
) -> Officer | None:
    officer_db = get_officer(session, officer_id)
    if officer_db is None:
        return None
    for key, value in officer.model_dump(exclude_unset=True).items():
        setattr(officer_db, key, value)
    session.add(officer_db)
    session.flush()
    session.refresh(officer_db)
    return officer_db


def delete_officer(session: Session, officer_id: int) -> Officer | None:
    officer_db = get_officer(session, officer_id)
    if officer_db is None:
        return None
    session.delete(officer_db)
    session.flush()
    return officer_db


def get_officers_with_role(session: Session, year: int, role: str) -> list[Officer]:
    return list(
        session.exec(
            select(Officer).where(Officer.year == year).where(Officer.role == role)
        ).all()
    )
