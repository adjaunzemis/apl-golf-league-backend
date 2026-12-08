import pytest
from sqlmodel import Session

from app.exceptions import NotFoundError, ValidationError
from app.models.division import DivisionCreate
from app.models.tee import TeeGender
from app.services import divisions as divisions_service
from tests.league_fixture import League


def division(division_id: int | None) -> DivisionCreate:
    return DivisionCreate(id=division_id, name="Division", gender=TeeGender.MENS)


def test_check_ids_belong_to_accepts_own_and_new_divisions(
    league: League, session: Session
):
    divisions_service.check_ids_belong_to(
        session,
        [division(league.flight_division_id), division(None)],
        {league.flight_division_id},
        owner="flight",
    )


def test_check_ids_belong_to_rejects_another_owners_division(
    league: League, session: Session
):
    with pytest.raises(
        ValidationError,
        match=rf"Division \(id={league.tournament_division_id}\) belongs to another flight",
    ):
        divisions_service.check_ids_belong_to(
            session,
            [division(league.tournament_division_id)],
            {league.flight_division_id},
            owner="flight",
        )


def test_check_ids_belong_to_missing_division(session: Session):
    with pytest.raises(NotFoundError, match=r"Division \(id=99999\) not found"):
        divisions_service.check_ids_belong_to(
            session, [division(99999)], set(), owner="tournament"
        )
