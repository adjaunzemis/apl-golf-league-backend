"""Write paths of the tournaments router: update, delete and posting rounds."""

import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.models.division import Division
from app.models.golfer import Golfer, GolferAffiliation
from app.models.hole import Hole
from app.models.hole_result import HoleResult
from app.models.round import Round
from app.models.tournament import Tournament
from app.models.tournament_division_link import TournamentDivisionLink
from app.models.tournament_round_link import TournamentRoundLink
from app.models.user import User
from tests.league_fixture import League


def tournament_payload(**overrides) -> dict:
    payload = {"name": "Tournament", "year": 2024, "course_id": 1}
    payload.update(overrides)
    return payload


# --- Update and delete ---------------------------------------------------------


def test_update_tournament(league: League, session: Session, client_admin):
    response = client_admin.put(
        f"/tournaments/{league.tournament_id}",
        json=tournament_payload(
            id=league.tournament_id, course_id=league.course_id, name="Renamed"
        ),
    )
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["name"] == "Renamed"

    session.rollback()  # committed changes survive a rollback
    session.expire_all()
    assert session.get(Tournament, league.tournament_id).name == "Renamed"


def test_update_tournament_not_found(client_admin: TestClient):
    response = client_admin.put("/tournaments/99999", json=tournament_payload(id=99999))
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json()["detail"] == "Tournament not found"


def test_update_tournament_missing_division(league: League, client_admin):
    response = client_admin.put(
        f"/tournaments/{league.tournament_id}",
        json=tournament_payload(
            id=league.tournament_id,
            course_id=league.course_id,
            divisions=[
                {
                    "id": 99999,
                    "name": "Ghost",
                    "gender": "MENS",
                    "primary_tee_id": league.mens_tee_id,
                    "secondary_tee_id": league.ladies_tee_id,
                }
            ],
        ),
    )
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json()["detail"] == "Division (id=99999) not found"


def test_update_tournament_unauthorized(league: League, client_non_admin):
    response = client_non_admin.put(
        f"/tournaments/{league.tournament_id}",
        json=tournament_payload(id=league.tournament_id),
    )
    assert response.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.xfail(
    strict=True,
    raises=IntegrityError,
    reason=(
        "Pre-existing bug, tracked in #326: deleting a tournament that still has "
        "division, team or round links violates their foreign keys (no ON "
        "DELETE behavior), in production as well."
    ),
)
def test_delete_tournament(league: League, session: Session, client_admin):
    response = client_admin.delete(f"/tournaments/{league.tournament_id}")
    assert response.status_code == status.HTTP_200_OK
    assert response.json() == {"ok": True}
    session.rollback()
    assert session.get(Tournament, league.tournament_id) is None


def test_delete_tournament_not_found(client_admin: TestClient):
    response = client_admin.delete("/tournaments/99999")
    assert response.status_code == status.HTTP_404_NOT_FOUND


# --- Posting tournament rounds -------------------------------------------------


def rounds_payload(session: Session, league: League, **round_overrides) -> dict:
    holes = session.exec(select(Hole).where(Hole.tee_id == league.mens_tee_id)).all()
    round_input = {
        "team_id": league.tournament_team_id,
        "golfer_ids": [league.tournament_golfer_id],
        "golfer_playing_handicap": 5,
        "course_id": league.course_id,
        "track_id": league.track_id,
        "tee_id": league.mens_tee_id,
        "holes": [{"hole_id": h.id, "gross_score": 4} for h in holes],
    }
    round_input.update(round_overrides)
    return {
        "tournament_id": league.tournament_id,
        "date_played": "2024-07-01T00:00:00Z",
        "rounds": [round_input],
    }


def test_post_tournament_rounds(league: League, session: Session, client_admin):
    response = client_admin.post(
        "/tournaments/rounds", json=rounds_payload(session, league)
    )
    assert response.status_code == status.HTTP_200_OK
    (summary,) = response.json()
    assert summary["golfer_name"] == "Tournament Golfer"
    assert summary["gross_score"] == 12  # three holes, 4 strokes each

    session.rollback()  # committed changes survive a rollback
    links = session.exec(
        select(TournamentRoundLink).where(
            TournamentRoundLink.tournament_id == league.tournament_id
        )
    ).all()
    assert summary["round_id"] in {link.round_id for link in links}
    hole_results = session.exec(
        select(HoleResult).where(HoleResult.round_id == summary["round_id"])
    ).all()
    assert len(hole_results) == 3


def test_post_tournament_rounds_saves_nothing_on_missing_hole(
    league: League, session: Session, client_admin
):
    payload = rounds_payload(session, league)
    payload["rounds"][0]["holes"].append({"hole_id": 99999, "gross_score": 4})
    rounds_before = len(session.exec(select(Round)).all())

    response = client_admin.post("/tournaments/rounds", json=payload)
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json()["detail"] == "Hole (id=99999) not found"

    session.rollback()
    assert len(session.exec(select(Round)).all()) == rounds_before


def test_post_tournament_rounds_tournament_not_found(
    league: League, session: Session, client_admin
):
    payload = rounds_payload(session, league)
    payload["tournament_id"] = 99999
    response = client_admin.post("/tournaments/rounds", json=payload)
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json()["detail"] == "Tournament (id=99999) not found"


def test_post_tournament_rounds_locked(league: League, session: Session, client_admin):
    tournament = session.get(Tournament, league.tournament_id)
    tournament.locked = True
    session.add(tournament)
    session.commit()

    response = client_admin.post(
        "/tournaments/rounds", json=rounds_payload(session, league)
    )
    assert response.status_code == status.HTTP_409_CONFLICT
    assert response.json()["detail"] == "Tournament 'Test Tournament (2024)' is locked"


@pytest.mark.parametrize(
    "override, detail",
    [
        ({"golfer_ids": [99999]}, "Golfer (id=99999) not found"),
        ({"team_id": 99999}, "Team (id=99999) not found"),
        ({"tee_id": 99999}, "Tee (id=99999) not found"),
    ],
)
def test_post_tournament_rounds_missing_records(
    league: League, session: Session, client_admin, override: dict, detail: str
):
    response = client_admin.post(
        "/tournaments/rounds", json=rounds_payload(session, league, **override)
    )
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json()["detail"] == detail


def test_post_tournament_rounds_skips_existing_round(
    league: League, session: Session, client_admin
):
    # The tournament golfer already has a round on the ladies tee for this
    # tournament, so no new round is created and nothing is written.
    payload = rounds_payload(session, league, tee_id=league.ladies_tee_id)
    response = client_admin.post("/tournaments/rounds", json=payload)
    assert response.status_code == status.HTTP_200_OK
    assert response.json() == []


def test_post_tournament_rounds_golfer_in_another_round(
    league: League, session: Session, client_admin
):
    partner = Golfer(name="Partner", affiliation=GolferAffiliation.APL_EMPLOYEE)
    session.add(partner)
    session.commit()
    payload = rounds_payload(
        session,
        league,
        tee_id=league.ladies_tee_id,
        golfer_ids=[league.tournament_golfer_id, partner.id],
    )
    response = client_admin.post("/tournaments/rounds", json=payload)
    assert response.status_code == status.HTTP_409_CONFLICT
    assert response.json()["detail"].startswith(
        "Golfer 'Tournament Golfer' already has a different round on this tee"
    )


@pytest.fixture()
def client_tournament_editor(client_as) -> TestClient:
    return client_as(
        User(username="editor", is_admin=False, edit_tournaments=True, disabled=False)
    )


def test_post_tournament_rounds_as_tournament_editor(
    league: League, session: Session, client_tournament_editor
):
    response = client_tournament_editor.post(
        "/tournaments/rounds", json=rounds_payload(session, league)
    )
    assert response.status_code == status.HTTP_200_OK
    assert len(response.json()) == 1


def test_post_tournament_rounds_not_authorized(
    league: League, session: Session, client_non_admin
):
    rounds_before = len(session.exec(select(Round)).all())
    response = client_non_admin.post(
        "/tournaments/rounds", json=rounds_payload(session, league)
    )
    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert response.json() == {
        "detail": "User not authorized to post tournament rounds"
    }
    assert len(session.exec(select(Round)).all()) == rounds_before


def test_post_tournament_rounds_requires_login(
    league: League, session: Session, client_unauthorized
):
    response = client_unauthorized.post(
        "/tournaments/rounds", json=rounds_payload(session, league)
    )
    assert response.status_code == status.HTTP_401_UNAUTHORIZED


def test_update_tournament_saves_nothing_when_division_missing(
    league: League, session: Session, client_admin
):
    response = client_admin.put(
        f"/tournaments/{league.tournament_id}",
        json=tournament_payload(
            id=league.tournament_id,
            course_id=league.course_id,
            name="Should not be saved",
            divisions=[
                {
                    "id": 99999,
                    "name": "Ghost",
                    "gender": "MENS",
                    "primary_tee_id": league.mens_tee_id,
                    "secondary_tee_id": league.ladies_tee_id,
                }
            ],
        ),
    )
    assert response.status_code == status.HTTP_404_NOT_FOUND

    session.rollback()
    session.expire_all()
    assert session.get(Tournament, league.tournament_id).name == "Test Tournament"


def test_read_tournament_with_unset_optional_fields(
    league: League, session: Session, client_unauthorized
):
    tournament = session.get(Tournament, league.tournament_id)
    tournament.secretary = None
    tournament.logo_url = None
    tournament.members_entry_fee = None
    session.add(tournament)
    session.commit()

    response = client_unauthorized.get(f"/tournaments/{league.tournament_id}")
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["secretary"] is None


def test_read_tournament_handicaps(league: League, client_unauthorized):
    # Used to fail: the scoring-record window started at a naive datetime (#323)
    response = client_unauthorized.get(f"/tournaments/handicaps/{league.tournament_id}")
    assert response.status_code == status.HTTP_200_OK
    golfer_handicaps, team_handicaps = response.json()
    assert [(g["team"], g["golfer"]) for g in golfer_handicaps] == [
        ("Tee Party", "Tournament Golfer")
    ]
    assert team_handicaps == []  # only computed for scramble tournaments


# --- Ids come from the URL, never the body (#407) --------------------------------


def tournament_names(session: Session) -> list[str]:
    session.expire_all()
    return sorted(t.name for t in session.exec(select(Tournament)))


def test_create_tournament_with_id(league: League, session: Session, client_admin):
    """A create used to update the tournament the id named."""
    before = tournament_names(session)

    response = client_admin.post(
        "/tournaments/",
        json=tournament_payload(id=league.tournament_id, course_id=league.course_id),
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json() == {"detail": "A new tournament can't have an id"}
    assert tournament_names(session) == before


def test_create_tournament_with_division_id(
    league: League, session: Session, client_admin
):
    """A create used to update the division the id named."""
    response = client_admin.post(
        "/tournaments/",
        json=tournament_payload(
            course_id=league.course_id,
            divisions=[
                {
                    "id": league.tournament_division_id,
                    "name": "Taken",
                    "gender": "MENS",
                    "primary_tee_id": league.mens_tee_id,
                    "secondary_tee_id": league.ladies_tee_id,
                }
            ],
        ),
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json() == {"detail": "A new tournament's divisions can't have ids"}
    session.expire_all()
    assert session.get(Division, league.tournament_division_id).name != "Taken"


def test_update_tournament_with_another_tournaments_id(
    league: League, session: Session, client_admin
):
    """The update used to change the tournament named in the body."""
    other = Tournament(name="Other", year=2024, course_id=league.course_id)
    session.add(other)
    session.commit()
    before = tournament_names(session)

    response = client_admin.put(
        f"/tournaments/{league.tournament_id}",
        json=tournament_payload(id=other.id, course_id=league.course_id),
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json() == {"detail": "Tournament id doesn't match the URL"}
    assert tournament_names(session) == before


def test_update_tournament_without_body_id(
    league: League, session: Session, client_admin
):
    """The update used to create a new tournament."""
    count = len(tournament_names(session))

    response = client_admin.put(
        f"/tournaments/{league.tournament_id}",
        json=tournament_payload(course_id=league.course_id, name="Renamed"),
    )

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["id"] == league.tournament_id
    assert len(tournament_names(session)) == count
    assert session.get(Tournament, league.tournament_id).name == "Renamed"


# --- Division ids must belong to the tournament in the URL (#413) ----------------


def division_payload(league: League, division_id: int) -> dict:
    return {
        "id": division_id,
        "name": "Renamed",
        "gender": "MENS",
        "primary_tee_id": league.mens_tee_id,
        "secondary_tee_id": league.ladies_tee_id,
    }


def test_update_tournament_with_flights_division(
    league: League, session: Session, client_admin
):
    """The update used to change the flight's division and link it to this
    tournament too."""
    name_before = session.get(Division, league.flight_division_id).name

    response = client_admin.put(
        f"/tournaments/{league.tournament_id}",
        json=tournament_payload(
            course_id=league.course_id,
            divisions=[division_payload(league, league.flight_division_id)],
        ),
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json() == {
        "detail": f"Division (id={league.flight_division_id}) belongs to another tournament"
    }
    session.rollback()
    session.expire_all()
    assert session.get(Division, league.flight_division_id).name == name_before
    assert (
        session.get(
            TournamentDivisionLink, (league.tournament_id, league.flight_division_id)
        )
        is None
    )


def test_update_tournament_with_own_division(
    league: League, session: Session, client_admin
):
    response = client_admin.put(
        f"/tournaments/{league.tournament_id}",
        json=tournament_payload(
            course_id=league.course_id,
            divisions=[division_payload(league, league.tournament_division_id)],
        ),
    )

    assert response.status_code == status.HTTP_200_OK
    session.rollback()
    session.expire_all()
    assert session.get(Division, league.tournament_division_id).name == "Renamed"


def test_post_tournament_rounds_score_out_of_range(
    league: League, session: Session, client_admin
):
    payload = rounds_payload(session, league)
    del payload["rounds"][0]["golfer_playing_handicap"]  # computed: no index, 0
    for hole in payload["rounds"][0]["holes"]:
        hole["gross_score"] = 15  # the old limit; 2 x par is at most 10 here
    rounds_before = len(session.exec(select(Round)).all())

    response = client_admin.post("/tournaments/rounds", json=payload)

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json()["detail"].startswith("Invalid scores for Tournament Golfer")
    session.rollback()
    assert len(session.exec(select(Round)).all()) == rounds_before
