import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from app.database import tournaments as db_tournaments
from app.exceptions import NotFoundError
from app.models.division import DivisionCreate
from app.models.team_golfer_link import TeamRole
from app.models.tee import TeeGender
from app.models.tournament import Tournament, TournamentCreate
from tests.league_fixture import League


def test_get_tournaments(session: Session, league: League):
    tournaments = db_tournaments.get_tournaments(
        session, tournament_ids=[league.tournament_id]
    )

    assert len(tournaments) == 1
    tournament = tournaments[0]
    assert tournament.id == league.tournament_id
    assert tournament.name == "Test Tournament"
    assert tournament.year == 2024
    assert tournament.course_id == league.course_id
    assert tournament.course == "Test Course"
    assert tournament.date is not None
    assert tournament.secretary == "Secretary"
    assert tournament.members_entry_fee == 50.0


def test_get_tournaments_empty(session: Session, league: League):
    assert db_tournaments.get_tournaments(session, tournament_ids=[]) == []
    assert db_tournaments.get_tournaments(session, tournament_ids=[99999]) == []


def test_get_divisions_in_tournaments(session: Session, league: League):
    divisions = db_tournaments.get_divisions_in_tournaments(
        session, tournament_ids=[league.tournament_id]
    )

    assert len(divisions) == 1
    division = divisions[0]
    assert division.id == league.tournament_division_id
    assert division.tournament_id == league.tournament_id
    assert division.name == "Forward"
    assert division.gender == TeeGender.LADIES
    assert division.primary_tee_id == league.ladies_tee_id
    assert division.primary_tee_name == "Red"
    assert division.secondary_tee_id == league.mens_tee_id
    assert division.secondary_tee_name == "Blue"
    assert division.primary_track_name == "Front"


def test_get_divisions_in_tournaments_empty(session: Session, league: League):
    assert (
        db_tournaments.get_divisions_in_tournaments(session, tournament_ids=[99999])
        == []
    )


def test_get_teams_in_tournaments(session: Session, league: League):
    teams = db_tournaments.get_teams_in_tournaments(
        session, tournament_ids=[league.tournament_id]
    )

    assert len(teams) == 1
    team = teams[0]
    assert team.id == league.tournament_team_id
    assert team.name == "Tee Party"
    assert team.tournament_id == league.tournament_id
    assert team.year == 2024
    assert [g.golfer_id for g in team.golfers] == [league.tournament_golfer_id]


def test_get_teams_in_tournaments_empty(session: Session, league: League):
    assert (
        db_tournaments.get_teams_in_tournaments(session, tournament_ids=[99999]) == []
    )


def test_get_tournament_team_golfers_for_teams(session: Session, league: League):
    golfers = db_tournaments.get_tournament_team_golfers_for_teams(
        session, team_ids=[league.tournament_team_id]
    )

    assert len(golfers) == 1
    golfer = golfers[0]
    assert golfer.team_id == league.tournament_team_id
    assert golfer.team_name == "Tee Party"
    assert golfer.golfer_id == league.tournament_golfer_id
    assert golfer.golfer_name == "Tournament Golfer"
    assert golfer.tournament_id == league.tournament_id
    assert golfer.tournament_name == "Test Tournament"
    assert golfer.division_id == league.tournament_division_id
    assert golfer.division_name == "Forward"
    assert golfer.role == TeamRole.CAPTAIN
    assert golfer.year == 2024
    assert golfer.handicap_index is None
    assert golfer.handicap_index_updated is None


def test_get_tournament_team_golfers_for_teams_excludes_flight_teams(
    session: Session, league: League
):
    golfers = db_tournaments.get_tournament_team_golfers_for_teams(
        session, team_ids=[league.home_team_id]
    )
    assert golfers == []


def test_upsert_tournament_creates_with_divisions(session: Session, league: League):
    tournament = db_tournaments.upsert_tournament(
        session,
        TournamentCreate(
            name="New",
            year=2025,
            course_id=league.course_id,
            divisions=[
                DivisionCreate(
                    name="New",
                    gender=TeeGender.MENS,
                    primary_tee_id=league.mens_tee_id,
                    secondary_tee_id=league.ladies_tee_id,
                )
            ],
        ),
    )
    assert tournament.id is not None
    assert [d.name for d in tournament.divisions] == ["New"]


def test_upsert_tournament_updates(session: Session, league: League):
    tournament = db_tournaments.upsert_tournament(
        session,
        TournamentCreate(
            id=league.tournament_id,
            name="Renamed",
            year=2024,
            course_id=league.course_id,
        ),
    )
    assert tournament.name == "Renamed"


def test_upsert_tournament_missing_records(session: Session, league: League):
    with pytest.raises(NotFoundError, match=r"Tournament \(id=99999\) not found"):
        db_tournaments.upsert_tournament(
            session,
            TournamentCreate(id=99999, name="X", year=2024, course_id=league.course_id),
        )
    with pytest.raises(NotFoundError, match=r"Division \(id=99999\) not found"):
        db_tournaments.upsert_tournament(
            session,
            TournamentCreate(
                id=league.tournament_id,
                name="X",
                year=2024,
                course_id=league.course_id,
                divisions=[
                    DivisionCreate(
                        id=99999,
                        name="New",
                        gender=TeeGender.MENS,
                        primary_tee_id=league.mens_tee_id,
                        secondary_tee_id=league.ladies_tee_id,
                    )
                ],
            ),
        )


@pytest.mark.xfail(
    strict=True,
    raises=IntegrityError,
    reason=(
        "Pre-existing bug, tracked in #326: deleting a tournament that still has "
        "division, team or round links violates their foreign keys (no ON "
        "DELETE behavior), in production as well."
    ),
)
def test_delete_tournament(session: Session, league: League):
    assert db_tournaments.delete_tournament(session, league.tournament_id) is not None
    assert db_tournaments.get_by_id(session, league.tournament_id) is None
    assert db_tournaments.delete_tournament(session, 99999) is None


def test_tournament_writes_do_not_commit(session: Session, league: League):
    db_tournaments.upsert_tournament(
        session,
        TournamentCreate(
            id=league.tournament_id, name="X", year=2024, course_id=league.course_id
        ),
    )
    session.rollback()
    session.expire_all()
    assert session.get(Tournament, league.tournament_id).name == "Test Tournament"


def test_get_tournaments_with_unset_optional_fields(session: Session, league: League):
    tournament = session.get(Tournament, league.tournament_id)
    for field in (
        "date",
        "logo_url",
        "secretary",
        "secretary_email",
        "secretary_phone",
        "signup_start_date",
        "signup_stop_date",
        "members_entry_fee",
        "non_members_entry_fee",
    ):
        setattr(tournament, field, None)
    session.add(tournament)
    session.commit()

    (data,) = db_tournaments.get_tournaments(session, [league.tournament_id])
    assert data.secretary is None
    assert data.date is None
    assert data.members_entry_fee is None


def test_get_round_results(session: Session, league: League):
    (result,) = db_tournaments.get_round_results(session, league.tournament_id)
    assert result.round_id == league.tournament_round_id
    assert result.team_id == league.tournament_team_id
    assert result.golfer_id == league.tournament_golfer_id
    assert [h.gross_score for h in result.holes] == [5, 4, 5]


def test_get_round_results_empty(session: Session, league: League):
    assert db_tournaments.get_round_results(session, 99999) == []
