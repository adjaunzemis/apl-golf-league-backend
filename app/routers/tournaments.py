from datetime import datetime, timezone
from http import HTTPStatus

from fastapi import APIRouter, Depends, Path, Query
from fastapi.exceptions import HTTPException
from sqlmodel import Session

from app.database import courses as db_courses
from app.database import golfers as db_golfers
from app.database import rounds as db_rounds
from app.database import teams as db_teams
from app.database import tournaments as db_tournaments
from app.database.exceptions import NotFoundError
from app.dependencies import get_current_active_user, get_sql_db_session
from app.models.base import APLGLBaseModel
from app.models.composite import TournamentData
from app.models.division import TournamentDivision
from app.models.hole_result import HoleResult
from app.models.responses import OkResponse
from app.models.round import Round, RoundResults, RoundSummary, RoundType, ScoringType
from app.models.tournament import (
    TournamentCreate,
    TournamentFreeAgent,
    TournamentInfo,
    TournamentRead,
    TournamentStandings,
    TournamentStatistics,
    TournamentTeam,
)
from app.models.user import User
from app.routers.matches import RoundInput
from app.tasks.tournaments import (
    TournamentGolferHandicapData,
    TournamentTeamHandicapData,
    compile_tournament_handicaps,
)
from app.utilities.apl_handicap_system import APLHandicapSystem

router = APIRouter(prefix="/tournaments", tags=["Tournaments"])


def ensure_tournament_exists(session: Session, tournament_id: int) -> None:
    """Raises 404 when the tournament doesn't exist."""
    if db_tournaments.get_by_id(session, tournament_id) is None:
        raise HTTPException(
            status_code=HTTPStatus.NOT_FOUND, detail="Tournament not found"
        )


class TournamentInput(APLGLBaseModel):
    tournament_id: int
    date_played: datetime
    rounds: list[RoundInput]


@router.get("/", response_model=list[TournamentInfo])
def read_tournaments(
    *,
    session: Session = Depends(get_sql_db_session),
    year: int = Query(default=None, ge=2000),
):
    tournament_ids = db_tournaments.get_ids(session=session, year=year)
    tournaments = [
        db_tournaments.get_info(session=session, tournament_id=tournament_id)
        for tournament_id in tournament_ids
    ]
    return sorted(tournaments, key=lambda t: t.date)


@router.get("/{tournament_id}", response_model=TournamentData)
def read_tournament(
    *, session: Session = Depends(get_sql_db_session), tournament_id: int
):
    # Query database for selected tournament, error if not found
    tournament_data = db_tournaments.get_tournaments(
        session=session, tournament_ids=(tournament_id,)
    )
    if (not tournament_data) or (len(tournament_data) == 0):
        raise HTTPException(
            status_code=HTTPStatus.NOT_FOUND, detail="Tournament not found"
        )
    tournament_data = tournament_data[0]
    # Add division and team data to selected tournament
    tournament_data.divisions = db_tournaments.get_divisions_in_tournaments(
        session=session, tournament_ids=(tournament_id,)
    )
    tournament_data.teams = db_tournaments.get_teams_in_tournaments(
        session=session, tournament_ids=(tournament_id,)
    )
    # Compile round data and add to selected tournament teams
    round_data = db_rounds.get_rounds_for_tournament(
        session=session, tournament_id=tournament_id
    )
    for team in tournament_data.teams:
        team.rounds = [round for round in round_data if round.team_id == team.id]
    return tournament_data


@router.post("/", response_model=TournamentRead)
def create_tournament(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    tournament: TournamentCreate,
):
    if not current_user.is_admin:
        raise HTTPException(
            status_code=HTTPStatus.UNAUTHORIZED,
            detail="User not authorized to create tournaments",
        )

    # TODO: Validate tournament data (e.g. division tees against tournament course tees)

    return save_tournament(session=session, tournament_data=tournament)


@router.put("/{tournament_id}", response_model=TournamentRead)
def update_tournament(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    tournament_id: int,
    tournament: TournamentCreate,
):
    if not current_user.is_admin:
        raise HTTPException(
            status_code=HTTPStatus.UNAUTHORIZED,
            detail="User not authorized to update tournaments",
        )

    tournament_db = db_tournaments.get_by_id(session, tournament_id)
    if not tournament_db:
        raise HTTPException(
            status_code=HTTPStatus.NOT_FOUND, detail="Tournament not found"
        )

    # TODO: Validate tournament data (e.g. division tees against tournament course tees)

    return save_tournament(session=session, tournament_data=tournament)


@router.delete("/{tournament_id}", response_model=OkResponse)
def delete_tournament(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    tournament_id: int,
):
    if not current_user.is_admin:
        raise HTTPException(
            status_code=HTTPStatus.UNAUTHORIZED,
            detail="User not authorized to create tournaments",
        )

    tournament_db = db_tournaments.delete_tournament(session, tournament_id)
    if not tournament_db:
        raise HTTPException(
            status_code=HTTPStatus.NOT_FOUND, detail="Tournament not found"
        )
    session.commit()
    return {"ok": True}


@router.post("/rounds", response_model=list[RoundSummary])
def post_tournament_rounds(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    tournament_input: TournamentInput,
):
    # TODO: Check user credentials
    ahs = APLHandicapSystem()
    tournament_db = db_tournaments.get_by_id(session, tournament_input.tournament_id)
    if not tournament_db:
        raise HTTPException(
            status_code=HTTPStatus.NOT_FOUND,
            detail=f"Tournament (id={tournament_input.tournament_id}) not found",
        )
    if tournament_db.locked:
        raise HTTPException(
            status_code=HTTPStatus.NOT_ACCEPTABLE,
            detail=f"Tournament '{tournament_db.name} ({tournament_db.year})' is locked",
        )

    round_ids = []
    for round_input in tournament_input.rounds:
        golfers_db = []
        for golfer_id in round_input.golfer_ids:
            golfer_db = db_golfers.get_by_id(session, golfer_id)
            if not golfer_db:
                raise HTTPException(
                    status_code=HTTPStatus.NOT_FOUND,
                    detail=f"Golfer (id={golfer_id}) not found",
                )
            golfers_db.append(golfer_db)
        team_db = db_teams.get_by_id(session, round_input.team_id)
        if not team_db:
            raise HTTPException(
                status_code=HTTPStatus.NOT_FOUND,
                detail=f"Team (id={round_input.team_id}) not found",
            )
        tee_db = db_courses.get_tee(session, round_input.tee_id)
        if not tee_db:
            raise HTTPException(
                status_code=HTTPStatus.NOT_FOUND,
                detail=f"Tee (id={round_input.tee_id}) not found",
            )
        tournament_rounds_db = db_rounds.find_tournament_rounds(
            session,
            tournament_id=tournament_db.id,
            team_id=team_db.id,
            golfer_id=golfer_db.id,
            tee_id=tee_db.id,
        )
        if (not tournament_rounds_db) or (len(tournament_rounds_db) == 0):
            round_db = db_rounds.create_round(
                session,
                Round(
                    tee_id=tee_db.id,
                    type=RoundType.TOURNAMENT,
                    scoring_type=(
                        ScoringType.INDIVIDUAL
                        if tournament_db.individual
                        else ScoringType.GROUP
                    ),
                    date_played=tournament_input.date_played,
                    date_updated=datetime.now(timezone.utc),
                ),
            )
            round_ids.append(round_db.id)

            db_rounds.add_round_to_tournament(session, tournament_db.id, round_db.id)

            for golfer_db in golfers_db:
                db_rounds.add_round_golfer(
                    session,
                    round_id=round_db.id,
                    golfer_id=golfer_db.id,
                    playing_handicap=round_input.golfer_playing_handicap,
                )

            for hole_result_input in round_input.holes:
                hole_db = db_courses.get_hole(session, hole_result_input.hole_id)
                if not hole_db:
                    raise HTTPException(
                        status_code=HTTPStatus.NOT_FOUND,
                        detail=f"Hole (id={hole_result_input.hole_id}) not found",
                    )
                handicap_strokes = ahs.compute_hole_handicap_strokes(
                    hole_db.stroke_index, round_input.golfer_playing_handicap
                )
                hole_result_db = HoleResult(
                    round_id=round_db.id,
                    hole_id=hole_result_input.hole_id,
                    handicap_strokes=handicap_strokes,
                    gross_score=hole_result_input.gross_score,
                    adjusted_gross_score=ahs.compute_hole_adjusted_gross_score(
                        par=hole_db.par,
                        stroke_index=hole_db.stroke_index,
                        score=hole_result_input.gross_score,
                        course_handicap=round_input.golfer_playing_handicap,
                    ),
                    net_score=(hole_result_input.gross_score - handicap_strokes),
                )
                db_rounds.add_hole_result(session, hole_result_db)

    # Commit all rounds together, so a missing record leaves nothing behind
    session.commit()

    return db_rounds.get_round_summaries(
        session=session, round_ids=round_ids
    )  # TODO: clean up implementation of response


@router.get("/info/{tournament_id}", response_model=TournamentInfo)
def get_info(
    *,
    session: Session = Depends(get_sql_db_session),
    tournament_id: int = Path(..., description="Tournament identifier"),
):
    ensure_tournament_exists(session, tournament_id)
    return db_tournaments.get_info(session=session, tournament_id=tournament_id)


@router.get("/divisions/{tournament_id}", response_model=list[TournamentDivision])
def get_divisions(
    *,
    session: Session = Depends(get_sql_db_session),
    tournament_id: int = Path(..., description="Tournament identifier"),
):
    return db_tournaments.get_divisions(session=session, tournament_id=tournament_id)


@router.get("/teams/{tournament_id}", response_model=list[TournamentTeam])
def get_teams(
    *,
    session: Session = Depends(get_sql_db_session),
    tournament_id: int = Path(..., description="Tournament identifier"),
):
    return db_tournaments.get_teams(session=session, tournament_id=tournament_id)


@router.get("/free-agents/{tournament_id}", response_model=list[TournamentFreeAgent])
def get_free_agents(
    *,
    session: Session = Depends(get_sql_db_session),
    tournament_id: int = Path(..., description="Tournament identifier"),
):
    return db_tournaments.get_free_agents(session=session, tournament_id=tournament_id)


@router.get("/rounds/{tournament_id}", response_model=list[RoundSummary])
def get_rounds(
    *,
    session: Session = Depends(get_sql_db_session),
    tournament_id: int = Path(..., description="Tournament identifier"),
):
    return db_tournaments.get_round_summaries(
        session=session, tournament_id=tournament_id
    )


@router.get("/team-rounds/{team_id}", response_model=list[RoundResults])
def get_rounds_for_team(
    *,
    session: Session = Depends(get_sql_db_session),
    team_id: int = Path(..., description="Team identifier"),
):
    if db_teams.get_tournament_id_for_team(session, team_id) is None:
        raise HTTPException(
            status_code=HTTPStatus.NOT_FOUND, detail="Tournament team not found"
        )
    return db_tournaments.get_rounds_for_team(session=session, team_id=team_id)


@router.get("/standings/{tournament_id}", response_model=TournamentStandings)
def get_standings(
    *,
    session: Session = Depends(get_sql_db_session),
    tournament_id: int = Path(..., description="Tournament identifier"),
):
    ensure_tournament_exists(session, tournament_id)
    return db_tournaments.get_standings(session=session, tournament_id=tournament_id)


@router.get("/statistics/{tournament_id}", response_model=TournamentStatistics)
def get_statistics(
    *,
    session: Session = Depends(get_sql_db_session),
    tournament_id: int = Path(..., description="Tournament identifier"),
):
    return db_tournaments.get_statistics(session=session, tournament_id=tournament_id)


@router.get(
    "/handicaps/{tournament_id}",
    response_model=tuple[
        list[TournamentGolferHandicapData], list[TournamentTeamHandicapData]
    ],
)
def get_handicaps(
    *,
    session: Session = Depends(get_sql_db_session),
    tournament_id: int = Path(..., description="Tournament identifier"),
):
    ensure_tournament_exists(session, tournament_id)
    return compile_tournament_handicaps(session=session, tournament_id=tournament_id)


def save_tournament(
    *, session: Session, tournament_data: TournamentCreate
) -> TournamentRead:
    """Creates or updates a tournament with its divisions, committing once."""
    try:
        tournament_db = db_tournaments.upsert_tournament(session, tournament_data)
    except NotFoundError as e:
        session.rollback()
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=str(e)) from e
    session.commit()
    session.refresh(tournament_db)
    return tournament_db
