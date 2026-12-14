from http import HTTPStatus

from fastapi import APIRouter, Depends, Path, Query
from fastapi.exceptions import HTTPException
from sqlmodel import Session

from app.database import teams as db_teams
from app.database import tournaments as db_tournaments
from app.dependencies import get_current_active_user, get_sql_db_session
from app.models.composite import TournamentData
from app.models.division import TournamentDivision
from app.models.round import RoundResults, RoundSummary
from app.models.tournament import (
    TournamentCreate,
    TournamentFreeAgentRead,
    TournamentGolferHandicapData,
    TournamentInfo,
    TournamentInput,
    TournamentPreview,
    TournamentRead,
    TournamentStandings,
    TournamentStatistics,
    TournamentTeam,
    TournamentTeamHandicapData,
    TournamentTeamRound,
    TournamentTeamScorecard,
)
from app.models.user import User
from app.services import tournaments as tournaments_service

router = APIRouter(prefix="/tournaments", tags=["Tournaments"])


def ensure_tournament_exists(session: Session, tournament_id: int) -> None:
    """Raises 404 when the tournament doesn't exist."""
    if db_tournaments.get_by_id(session, tournament_id) is None:
        raise HTTPException(
            status_code=HTTPStatus.NOT_FOUND, detail="Tournament not found"
        )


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
    return tournaments_service.get_tournament_data(session, tournament_id)


@router.post("/", status_code=HTTPStatus.CREATED, response_model=TournamentRead)
def create_tournament(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    tournament: TournamentCreate,
):
    if not current_user.is_admin:
        raise HTTPException(
            status_code=HTTPStatus.FORBIDDEN,
            detail="User not authorized to create tournaments",
        )

    return tournaments_service.create_tournament(session, tournament)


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
            status_code=HTTPStatus.FORBIDDEN,
            detail="User not authorized to update tournaments",
        )

    return tournaments_service.update_tournament(session, tournament_id, tournament)


@router.delete("/{tournament_id}", status_code=HTTPStatus.NO_CONTENT)
def delete_tournament(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    tournament_id: int,
) -> None:
    if not current_user.is_admin:
        raise HTTPException(
            status_code=HTTPStatus.FORBIDDEN,
            detail="User not authorized to delete tournaments",
        )

    tournaments_service.delete_tournament(session, tournament_id)


@router.post("/rounds", response_model=list[RoundSummary])
def post_tournament_rounds(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    tournament_input: TournamentInput,
):
    if not (current_user.is_admin or current_user.edit_tournaments):
        raise HTTPException(
            status_code=HTTPStatus.FORBIDDEN,
            detail="User not authorized to post tournament rounds",
        )

    return tournaments_service.post_rounds(session, tournament_input)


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


@router.get(
    "/free-agents/{tournament_id}", response_model=list[TournamentFreeAgentRead]
)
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


@router.get(
    "/{tournament_id}/teams/{team_id}/scorecard",
    response_model=TournamentTeamScorecard,
)
def read_team_scorecard(
    *,
    session: Session = Depends(get_sql_db_session),
    tournament_id: int,
    team_id: int,
):
    """A blank scorecard for the team: its rounds, tees, playing handicaps
    and strokes per hole."""
    return tournaments_service.get_team_scorecard(session, tournament_id, team_id)


@router.get(
    "/{tournament_id}/teams/{team_id}/team-rounds",
    response_model=list[TournamentTeamRound],
)
def read_team_rounds(
    *,
    session: Session = Depends(get_sql_db_session),
    tournament_id: int,
    team_id: int,
):
    """The team's score on each hole of each track, from its posted rounds,
    under the tournament's format."""
    return tournaments_service.get_team_rounds(session, tournament_id, team_id)


@router.post("/{tournament_id}/rounds/preview", response_model=TournamentPreview)
def preview_tournament_rounds(
    *,
    session: Session = Depends(get_sql_db_session),
    tournament_id: int,
    tournament_input: TournamentInput,
):
    """What posting these rounds would give, without saving them."""
    return tournaments_service.preview_rounds(session, tournament_id, tournament_input)


@router.get("/standings/{tournament_id}", response_model=TournamentStandings)
def get_standings(
    *,
    session: Session = Depends(get_sql_db_session),
    tournament_id: int = Path(..., description="Tournament identifier"),
):
    ensure_tournament_exists(session, tournament_id)
    return tournaments_service.get_standings(session, tournament_id)


@router.get("/statistics/{tournament_id}", response_model=TournamentStatistics)
def get_statistics(
    *,
    session: Session = Depends(get_sql_db_session),
    tournament_id: int = Path(..., description="Tournament identifier"),
):
    return tournaments_service.get_statistics(session, tournament_id)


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
    return tournaments_service.compile_tournament_handicaps(
        session=session, tournament_id=tournament_id
    )
