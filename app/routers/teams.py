import copy
import re
from http import HTTPStatus

from fastapi import APIRouter, Depends, Query, status
from fastapi.exceptions import HTTPException
from loguru import logger
from sqlmodel import Session

from app.database import flights as db_flights
from app.database import matches as db_matches
from app.database import payments as db_payments
from app.database import teams as db_teams
from app.database import tournaments as db_tournaments
from app.dependencies import get_current_active_user, get_sql_db_session
from app.models.base import APLGLBaseModel
from app.models.composite import FlightTeamWithMatchData
from app.models.payment import (
    LeagueDuesPayment,
    LeagueDuesType,
    TournamentEntryFeePayment,
    TournamentEntryFeeType,
)
from app.models.team import Team, TeamRead
from app.models.team_golfer_link import TeamRole
from app.models.user import User
from app.utilities.golfer_statistics import compute_golfer_statistics_for_matches

router = APIRouter(prefix="/teams", tags=["Teams"])


class TeamGolferSignupData(APLGLBaseModel):
    golfer_id: int
    golfer_name: str
    role: TeamRole
    division_id: int


class TeamSignupData(APLGLBaseModel):
    flight_id: int | None = None
    tournament_id: int | None = None
    name: str
    golfer_data: list[TeamGolferSignupData]


@router.get("/", response_model=list[TeamRead])
def read_teams(
    *,
    session: Session = Depends(get_sql_db_session),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, le=100),
):
    return db_teams.get_teams(session, offset=offset, limit=limit)


@router.get("/{team_id}", response_model=FlightTeamWithMatchData)
def read_team(*, session: Session = Depends(get_sql_db_session), team_id: int):
    team_db = db_teams.get_by_id(session, team_id)
    if team_db is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Team not found"
        )

    flight_id = db_teams.get_flight_id_for_team(session, team_id)
    if flight_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Team '{team_db.name}' is not on a flight",
        )

    team_matches = db_matches.get_matches_for_teams(
        session=session, team_ids=(team_id,)
    )
    team_golfers = db_flights.get_flight_team_golfers_for_teams(
        session=session, team_ids=(team_id,)
    )
    for golfer in team_golfers:
        golfer.statistics = compute_golfer_statistics_for_matches(
            golfer.golfer_id, team_matches
        )
    return FlightTeamWithMatchData(
        id=team_db.id,
        name=team_db.name,
        year=team_golfers[0].year,
        flight_id=flight_id,
        golfers=team_golfers,
        matches=team_matches,
    )


@router.post("/", response_model=TeamRead)
def create_team(
    *, session: Session = Depends(get_sql_db_session), team_data: TeamSignupData
):
    # Validate sign-ups
    validate_team_signup_data(session=session, team_data=team_data)

    # Create team
    if team_data.flight_id:
        team_db = create_team_for_flight(session=session, team_data=team_data)
    elif team_data.tournament_id:
        team_db = create_team_for_tournament(session=session, team_data=team_data)
    else:
        raise HTTPException(
            status_code=HTTPStatus.BAD_REQUEST,
            detail="Invalid team data, must specify flight or tournament id",
        )

    # Commit the team, its links, golfers and fees together
    session.commit()
    session.refresh(team_db)
    return team_db


@router.put("/{team_id}", response_model=TeamRead)
def update_team(
    *,
    session: Session = Depends(get_sql_db_session),
    team_id: int,
    team_data: TeamSignupData,
):
    # Check for existing team
    team_db = db_teams.get_by_id(session, team_id)
    if not team_db:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail="Team not found")

    # Validate sign-ups
    validate_team_signup_data(
        session=session, team_data=team_data, exclude_team_id=team_db.id
    )

    # Update team
    team_db = update_team_signups(session=session, team_data=team_data, team_db=team_db)
    session.commit()
    session.refresh(team_db)
    return team_db


@router.delete("/{team_id}", response_model=TeamRead)
def delete_team(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    team_id: int,
):
    if not current_user.is_admin:
        raise HTTPException(
            status_code=HTTPStatus.FORBIDDEN, detail="User not allowed to delete teams"
        )

    team_db = db_teams.get_by_id(session, team_id)
    if not team_db:
        raise HTTPException(status_code=404, detail="Team not found")

    # Remove all golfer, flight, and tournament team links
    if flight_id := db_teams.get_flight_id_for_team(session, team_id):
        update_team_signups(
            session=session,
            team_data=TeamSignupData(
                flight_id=flight_id, name=team_db.name, golfer_data=[]
            ),
            team_db=team_db,
        )

        for flight_team_link_db in db_teams.remove_team_from_flights(session, team_id):
            logger.info(
                f"Deleting flight-team link: flight_id={flight_team_link_db.flight_id}"
            )

    if tournament_id := db_teams.get_tournament_id_for_team(session, team_id):
        update_team_signups(
            session=session,
            team_data=TeamSignupData(
                tournament_id=tournament_id, name=team_db.name, golfer_data=[]
            ),
            team_db=team_db,
        )

        for tournament_team_link_db in db_teams.remove_team_from_tournaments(
            session, team_id
        ):
            logger.info(
                f"Deleting tournament-team link: tournament_id={tournament_team_link_db.tournament_id}"
            )

    # Remove team
    logger.info(f"Deleting team: id={team_db.id}")
    db_teams.delete_team(session, team_db)

    # Commit database changes
    session.commit()
    return team_db


def validate_team_signup_data(
    *,
    session: Session,
    team_data: TeamSignupData,
    exclude_team_id: int | None = None,
) -> None:
    """Raises exception if given team signup data is not valid for creation/update."""
    # Check if flight/tournament selection is valid
    if (team_data.flight_id and team_data.tournament_id) or (
        not team_data.flight_id and not team_data.tournament_id
    ):
        raise HTTPException(
            status_code=HTTPStatus.BAD_REQUEST,
            detail="Invalid team data, must specify exactly one flight or tournament id",
        )

    # Check if team name is unique
    if team_data.flight_id:
        team_db = db_teams.find_flight_team_by_name(
            session,
            flight_id=team_data.flight_id,
            name=team_data.name,
            exclude_team_id=exclude_team_id,
        )
        if team_db:
            raise HTTPException(
                status_code=HTTPStatus.CONFLICT,
                detail=f"Team '{team_data.name}' already exists in this flight",
            )
    elif team_data.tournament_id:
        team_db = db_teams.find_tournament_team_by_name(
            session,
            tournament_id=team_data.tournament_id,
            name=team_data.name,
            exclude_team_id=exclude_team_id,
        )
        if team_db:
            raise HTTPException(
                status_code=HTTPStatus.CONFLICT,
                detail=f"Team '{team_data.name}' already exists in this tournament",
            )

    # Check valid length and allowed characters for name
    if len(team_data.name) < 3:
        raise HTTPException(
            status_code=HTTPStatus.BAD_REQUEST,
            detail="Invalid team name, too short (min: 3 characters)",
        )

    if len(team_data.name) > 32:
        raise HTTPException(
            status_code=HTTPStatus.BAD_REQUEST,
            detail="Invalid team name, too long (max: 32 characters)",
        )

    if not bool(re.fullmatch(r"[a-zA-Z0-9\s\-\']+", team_data.name)):
        raise HTTPException(
            status_code=HTTPStatus.BAD_REQUEST,
            detail="Invalid team name, alphanumeric characters only",
        )

    # Check for duplicate golfers in signup
    golfer_id_list = [team_golfer.golfer_id for team_golfer in team_data.golfer_data]
    if len(golfer_id_list) != len(set(golfer_id_list)):
        raise HTTPException(
            status_code=HTTPStatus.CONFLICT,
            detail=f"Team '{team_data.name}' contains duplicate golfer sign-ups",
        )

    # Check if:
    # - golfers already exist on other teams in this flight/tournament (non-substitute)
    # - exactly one captain was designated.
    if team_data.flight_id is not None:
        existing_golfer_ids = db_teams.get_golfer_ids_in_flight(
            session, flight_id=team_data.flight_id, exclude_team_id=exclude_team_id
        )
    elif team_data.tournament_id is not None:
        existing_golfer_ids = db_teams.get_golfer_ids_in_tournament(
            session,
            tournament_id=team_data.tournament_id,
            exclude_team_id=exclude_team_id,
        )
    team_has_captain = False
    for team_golfer in team_data.golfer_data:
        if team_golfer.golfer_id in existing_golfer_ids:
            raise HTTPException(
                status_code=HTTPStatus.CONFLICT,
                detail=f"Golfer '{team_golfer.golfer_name}' is already on a team",
            )
        if team_golfer.role == TeamRole.CAPTAIN:
            if team_has_captain:
                raise HTTPException(
                    status_code=HTTPStatus.CONFLICT,
                    detail=f"Team '{team_data.name}' cannot have more than one captain",
                )
            team_has_captain = True
    if not team_has_captain:
        raise HTTPException(
            status_code=HTTPStatus.CONFLICT,
            detail=f"Team '{team_data.name}' must have a captain",
        )


def add_golfer_to_team_for_flight(
    *, session: Session, team_golfer: TeamGolferSignupData, team_id: int, flight_id: int
) -> None:
    # Add team-golfer link
    db_teams.add_golfer_link(
        session,
        team_id=team_id,
        golfer_id=team_golfer.golfer_id,
        division_id=team_golfer.division_id,
        role=team_golfer.role,
    )

    # Add registrations/payment (as needed)
    if team_golfer.role != TeamRole.SUBSTITUTE:
        flight_db = db_flights.get_by_id(session, flight_id)
        flight_dues_amount = db_payments.get_league_dues_amount(
            session, flight_db.year, LeagueDuesType.FLIGHT_DUES
        )
        golfer_dues_payment_db = db_payments.find_league_dues_payment(
            session,
            golfer_id=team_golfer.golfer_id,
            year=flight_db.year,
            type=LeagueDuesType.FLIGHT_DUES,
        )
        if not golfer_dues_payment_db:
            db_payments.create_league_dues_payment(
                session,
                LeagueDuesPayment(
                    golfer_id=team_golfer.golfer_id,
                    year=flight_db.year,
                    type=LeagueDuesType.FLIGHT_DUES,
                    amount_due=flight_dues_amount,
                ),
            )


def create_team_for_flight(*, session: Session, team_data: TeamSignupData) -> TeamRead:
    # Add team to database, linked to the flight
    team_db = db_teams.create_team(session, team_data.name)
    db_teams.add_team_to_flight(
        session, team_id=team_db.id, flight_id=team_data.flight_id
    )

    # Add golfers to team
    for team_golfer in team_data.golfer_data:
        add_golfer_to_team_for_flight(
            session=session,
            team_golfer=team_golfer,
            team_id=team_db.id,
            flight_id=team_data.flight_id,
        )

    # Return new team
    return team_db


def add_golfer_to_team_for_tournament(
    *,
    session: Session,
    team_golfer: TeamGolferSignupData,
    team_id: int,
    tournament_id: int,
) -> None:
    # Add team-golfer link
    db_teams.add_golfer_link(
        session,
        team_id=team_id,
        golfer_id=team_golfer.golfer_id,
        division_id=team_golfer.division_id,
        role=team_golfer.role,
    )

    # Add registrations/payment (as needed)
    tournament_db = db_tournaments.get_by_id(session, tournament_id)
    golfer_dues_payment_db = db_payments.find_league_dues_payment(
        session, golfer_id=team_golfer.golfer_id, year=tournament_db.year
    )
    if (
        not golfer_dues_payment_db
    ):  # no dues payment found for golfer, pay non-member fee
        entry_fee_payment_db = TournamentEntryFeePayment(
            golfer_id=team_golfer.golfer_id,
            year=tournament_db.year,
            tournament_id=tournament_db.id,
            type=TournamentEntryFeeType.NON_MEMBER_FEE,
            amount_due=tournament_db.non_members_entry_fee,
        )
    else:  # dues payment found for golfer, pay member fee
        entry_fee_payment_db = TournamentEntryFeePayment(
            golfer_id=team_golfer.golfer_id,
            year=tournament_db.year,
            tournament_id=tournament_db.id,
            type=TournamentEntryFeeType.MEMBER_FEE,
            amount_due=tournament_db.members_entry_fee,
        )
    db_payments.create_tournament_entry_fee_payment(session, entry_fee_payment_db)


def create_team_for_tournament(
    *,
    session: Session = Depends(get_sql_db_session),
    team_data: TeamSignupData,
) -> TeamRead:
    # Validate golfers in signup
    validate_team_signup_data(session=session, team_data=team_data)

    # Add team to database, linked to the tournament
    team_db = db_teams.create_team(session, team_data.name)
    db_teams.add_team_to_tournament(
        session, team_id=team_db.id, tournament_id=team_data.tournament_id
    )

    # Add team-golfer links
    for team_golfer in team_data.golfer_data:
        add_golfer_to_team_for_tournament(
            session=session,
            team_golfer=team_golfer,
            team_id=team_db.id,
            tournament_id=team_data.tournament_id,
        )

    # Return new team
    return team_db


def update_team_signups(
    *, session: Session, team_data: TeamSignupData, team_db: Team
) -> TeamRead:
    """Updates a team's golfers, fees and name. The caller commits."""
    # Update/remove existing golfers on team
    existing_golfer_ids = copy.deepcopy([golfer.id for golfer in team_db.golfers])
    updated_golfer_ids = [golfer.golfer_id for golfer in team_data.golfer_data]
    for existing_golfer in team_db.golfers:
        team_golfer_link_db = db_teams.get_golfer_link(
            session, team_id=team_db.id, golfer_id=existing_golfer.id
        )
        if not team_golfer_link_db:
            raise HTTPException(
                status_code=HTTPStatus.INTERNAL_SERVER_ERROR,
                detail=f"Unable to find link for golfer '{existing_golfer.name}' to team '{team_db.name}' (id={team_db.id})",
            )
        if existing_golfer.id not in updated_golfer_ids:  # remove
            logger.info(
                f"Deleting team-golfer link: golfer_id={team_golfer_link_db.golfer_id}, team_id={team_golfer_link_db.team_id}"
            )
            db_teams.delete_golfer_link(session, team_golfer_link_db)

            if team_data.flight_id:  # delete flight dues record if unpaid and golfer not on other flight teams
                flight_year = db_flights.get_by_id(session, team_data.flight_id).year
                other_teams_db = db_teams.get_golfer_flight_team_links_in_year(
                    session,
                    golfer_id=existing_golfer.id,
                    year=flight_year,
                    exclude_team_id=team_db.id,
                )
                if len(other_teams_db) == 0:
                    payment_db = db_payments.find_league_dues_payment(
                        session, golfer_id=existing_golfer.id, year=flight_year
                    )
                    if (payment_db is not None) and (payment_db.amount_paid == 0):
                        logger.info(
                            f"Deleting league dues payment record: golfer_id={payment_db.golfer_id}, year={flight_year}"
                        )
                        db_payments.delete_league_dues_payment(session, payment_db)
            elif team_data.tournament_id:  # delete tournament entry fee if unpaid
                payment_db = db_payments.find_tournament_entry_fee_payment(
                    session,
                    tournament_id=team_data.tournament_id,
                    golfer_id=existing_golfer.id,
                )
                if (payment_db is not None) and (payment_db.amount_paid == 0):
                    logger.info(
                        f"Deleting tournament entry fee payment record: tournament_id={payment_db.tournament_id}, golfer_id={payment_db.golfer_id}"
                    )
                    db_payments.delete_tournament_entry_fee_payment(session, payment_db)
            else:
                raise HTTPException(
                    status_code=HTTPStatus.BAD_REQUEST,
                    detail="Invalid team data, must specify flight or tournament id",
                )
        else:  # update
            for golfer_data in team_data.golfer_data:
                if golfer_data.golfer_id == existing_golfer.id:
                    db_teams.update_golfer_link(
                        session,
                        team_golfer_link_db,
                        division_id=golfer_data.division_id,
                        role=golfer_data.role,
                    )

    # Add new golfers on team
    for golfer_data in team_data.golfer_data:
        if golfer_data.golfer_id not in existing_golfer_ids:
            if team_data.flight_id:
                add_golfer_to_team_for_flight(
                    session=session,
                    team_golfer=golfer_data,
                    team_id=team_db.id,
                    flight_id=team_data.flight_id,
                )
            elif team_data.tournament_id:
                add_golfer_to_team_for_tournament(
                    session=session,
                    team_golfer=golfer_data,
                    team_id=team_db.id,
                    tournament_id=team_data.tournament_id,
                )
            else:
                raise HTTPException(
                    status_code=HTTPStatus.BAD_REQUEST,
                    detail="Invalid team data, must specify flight or tournament id",
                )

    # Update team name
    db_teams.rename_team(session, team_db, team_data.name)
    return team_db
