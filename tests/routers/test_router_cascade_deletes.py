"""Deleting records that other rows still refer to.

The database's foreign keys have no ON DELETE behavior, so these deletes fail
with a foreign key violation, in production (Postgres) as well as here. #326
adds cascades; these strict xfails become normal tests then.
"""

import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.models.match_round_link import MatchRoundLink
from app.models.round import Round
from tests.league_fixture import League

CASCADE = (
    "Pre-existing bug, tracked in #326: the delete violates foreign keys from "
    "rows that still refer to the record (no ON DELETE behavior)."
)


@pytest.mark.xfail(strict=True, raises=IntegrityError, reason=CASCADE)
def test_delete_flight_with_teams_and_matches(league: League, client_admin: TestClient):
    response = client_admin.delete(f"/flights/{league.flight_id}")
    assert response.status_code == status.HTTP_200_OK


def test_delete_match_with_rounds(
    league: League, session: Session, client_admin: TestClient
):
    # Works today: SQLAlchemy removes the match-round links (a relationship on
    # Match). The rounds themselves are kept.
    response = client_admin.delete(f"/matches/{league.match_id}")
    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert response.content == b""

    session.rollback()
    links = session.exec(
        select(MatchRoundLink).where(MatchRoundLink.match_id == league.match_id)
    ).all()
    assert links == []
    assert session.get(Round, league.home_round_id) is not None


@pytest.mark.xfail(strict=True, raises=IntegrityError, reason=CASCADE)
def test_delete_team_with_matches(league: League, client_admin: TestClient):
    response = client_admin.delete(f"/teams/{league.home_team_id}")
    assert response.status_code == status.HTTP_200_OK
