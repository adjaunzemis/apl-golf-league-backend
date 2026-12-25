"""Flight rules: saving flights, moving teams and initializing schedules."""

from loguru import logger
from sqlmodel import Session

from app.database import flights as db_flights
from app.database import matches as db_matches
from app.database import rounds as db_rounds
from app.database import teams as db_teams
from app.exceptions import ConflictError, NotFoundError, ValidationError
from app.models.composite import FlightData
from app.models.flight import (
    Flight,
    FlightCreate,
    FlightGolferStatistics,
    FlightSeed,
    FlightStatistics,
    FlightTeam,
)
from app.models.match import MatchCreate, MatchSummary
from app.models.team import Team
from app.services import divisions as divisions_service
from app.services import highlights as highlights_service
from app.utilities.golfer_statistics import add_round


def get_flight_data(session: Session, flight_id: int) -> FlightData:
    """The flight with its divisions, teams and match summaries.

    Raises NotFoundError if the flight doesn't exist.
    """
    flights = db_flights.get_flights(session=session, flight_ids=(flight_id,))
    if not flights:
        raise NotFoundError("Flight not found")
    flight_data = flights[0]
    flight_data.divisions = db_flights.get_divisions_in_flights(
        session=session, flight_ids=(flight_id,)
    )
    flight_data.teams = db_flights.get_teams_in_flights(
        session=session, flight_ids=(flight_id,)
    )
    team_matches = db_matches.get_matches_for_teams(
        session=session, team_ids=[t.id for t in flight_data.teams]
    )
    flight_data.matches = [
        MatchSummary(
            match_id=match.match_id,
            home_team_id=match.home_team_id,
            home_team_name=match.home_team_name,
            away_team_id=match.away_team_id,
            away_team_name=match.away_team_name,
            flight_name=match.flight_name,
            week=match.week,
            home_score=match.home_score,
            away_score=match.away_score,
        )
        for match in team_matches
    ]
    return flight_data


def create_flight(session: Session, flight_data: FlightCreate) -> Flight:
    """Saves a new flight with its divisions.

    Raises ValidationError if the flight or a division has an id: creating
    never changes an existing record (#407).
    """
    if flight_data.id is not None:
        raise ValidationError("A new flight can't have an id")
    if any(division.id is not None for division in flight_data.divisions or []):
        raise ValidationError("A new flight's divisions can't have ids")
    # TODO: Validate flight data (e.g. division tees against flight home-course tees)
    return _save_flight(session, flight_data)


def update_flight(
    session: Session, flight_id: int, flight_data: FlightCreate
) -> Flight:
    """Saves changes to a flight and its divisions.

    Raises NotFoundError if the flight, or a division referenced by id, doesn't
    exist, and ValidationError if the data names another flight or another
    flight's or tournament's division; nothing is saved then.
    """
    flight_db = db_flights.get_by_id(session, flight_id)
    if flight_db is None:
        raise NotFoundError("Flight not found")
    if flight_data.id not in (None, flight_id):
        raise ValidationError("Flight id doesn't match the URL")
    divisions_service.check_ids_belong_to(
        session,
        flight_data.divisions or [],
        {division.id for division in flight_db.divisions},
        owner="flight",
    )
    # TODO: Validate flight data (e.g. division tees against flight home-course tees)
    flight_db = db_flights.upsert_flight(
        session, flight_data.model_copy(update={"id": flight_id})
    )
    # Becoming a playoff flight, or no longer one, changes its highlights (#487)
    highlights_service.refresh_flight_highlights(session, flight_id)
    session.commit()
    session.refresh(flight_db)
    return flight_db


def delete_flight(session: Session, flight_id: int) -> None:
    """Raises NotFoundError if the flight doesn't exist."""
    if db_flights.delete_flight(session, flight_id) is None:
        raise NotFoundError("Flight not found")
    session.commit()
    # TODO: Delete linked resources (divisions, teams, etc.)


def _save_flight(session: Session, flight_data: FlightCreate) -> Flight:
    """Commits once: if a division is missing, the upsert raises NotFoundError
    before the commit and nothing is saved."""
    flight_db = db_flights.upsert_flight(session, flight_data)
    session.commit()
    session.refresh(flight_db)
    return flight_db


def set_seeds(
    session: Session, flight_id: int, seeds: list[FlightSeed]
) -> list[FlightTeam]:
    """Replaces a playoff flight's seeds (#486); a team left out gets none.

    Raises NotFoundError if the flight doesn't exist, and ValidationError if it
    isn't a playoff flight, a team is listed twice or isn't in the flight, or
    two teams share a seed; nothing is saved then.
    """
    flight_db = db_flights.get_by_id(session, flight_id)
    if flight_db is None:
        raise NotFoundError("Flight not found")
    if not flight_db.is_playoff:
        raise ValidationError("Only playoff flights have seeds")
    team_ids = [entry.team_id for entry in seeds]
    if len(set(team_ids)) != len(team_ids):
        raise ValidationError("A team can only have one seed")
    numbers = [entry.seed for entry in seeds]
    if len(set(numbers)) != len(numbers):
        raise ValidationError("Two teams can't share a seed")
    flight_team_ids = {
        link.team_id for link in db_flights.get_team_links(session, flight_id)
    }
    outside = [team_id for team_id in team_ids if team_id not in flight_team_ids]
    if outside:
        raise ValidationError(f"Team id={outside[0]} isn't in this flight")

    db_flights.set_seeds(
        session, flight_id, {entry.team_id: entry.seed for entry in seeds}
    )
    # Upsets depend on the seeds (#487)
    highlights_service.refresh_flight_highlights(session, flight_id)
    session.commit()
    return db_flights.get_teams(session=session, flight_id=flight_id)


def move_team(session: Session, team_id: int, flight_id: int) -> Team:
    """Moves a team without matches to another flight in the same year.

    Each golfer moves to the division with the same name in the new flight.
    """
    team_db = db_teams.get_by_id(session=session, team_id=team_id)
    if team_db is None:
        raise NotFoundError("Team not found")

    if len(db_teams.get_matches(session=session, team_id=team_id)) > 0:
        raise ValidationError("Cannot move team with allocated matches")

    if team_db.flight.id == flight_id:
        raise ValidationError("Team is already on requested flight")

    new_flight_db = db_flights.get_by_id(session=session, flight_id=flight_id)
    if new_flight_db is None:
        raise NotFoundError("New flight not found")

    if new_flight_db.year != team_db.flight.year:
        raise ValidationError("Cannot move team between flights from different years")

    ftl_db = db_flights.get_team_link(session=session, team_id=team_db.id)
    if ftl_db is None:
        raise ValidationError(f"Unable to link team id={team_db.id} to a flight")
    db_flights.move_team_link(session, ftl_db, new_flight_db.id)

    new_flight_divisions = {
        division_db.name: division_db
        for division_db in db_flights.get_divisions(
            session=session, flight_id=flight_id
        )
    }
    team_golfers = {
        golfer_db.golfer_id: golfer_db
        for golfer_db in db_teams.get_golfers(session=session, team_id=team_id)
    }

    for tgl_db in db_teams.get_golfer_links(session, team_id):
        golfer_db = team_golfers.get(tgl_db.golfer_id)
        if golfer_db is None:
            raise NotFoundError(
                f"Unable to find golfer id={tgl_db.golfer_id} in team id={tgl_db.team_id}"
            )

        new_division_db = new_flight_divisions.get(golfer_db.division_name)
        if new_division_db is None:
            raise NotFoundError(
                f"Unable to find division with name={golfer_db.division_name} "
                f"in flight id={flight_id}"
            )

        db_teams.replace_golfer_link_division(session, tgl_db, new_division_db.id)

    session.commit()
    session.refresh(team_db)
    return team_db


# --- Schedules -------------------------------------------------------------------
# Predefined round-robin schedules, by (weeks, number of teams). Row w is week
# w + 1; entry i is the 1-based position of team i's opponent, or None for a bye.

MATCHUP_MATRICES: dict[tuple[int, int], list[list[int | None]]] = {
    (18, 5): [
        [4, 3, 2, 1, None],  # week 1
        [2, 1, 5, None, 3],  # week 2
        [5, 4, None, 2, 1],  # week 3
        [3, None, 1, 5, 4],  # week 4
        [None, 5, 4, 3, 2],  # week 5
        [4, 3, 2, 1, 4],  # week 6 (extra: 5 vs 4)
        [2, 1, 5, None, 3],  # week 7
        [5, 4, 1, 2, 1],  # week 8 (extra: 3 vs 1)
        [3, None, 1, 5, 4],  # week 9
        [None, 5, 4, 3, 2],  # week 10
        [4, 3, 2, 1, None],  # week 11
        [2, 1, 5, 3, 3],  # week 12 (extra: 4 vs 3)
        [5, 4, None, 2, 1],  # week 13
        [3, 5, 1, 5, 4],  # week 14 (extra: 2 vs 5)
        [None, 5, 4, 3, 2],  # week 15
        [4, 3, 2, 1, None],  # week 16
        [2, 1, 5, None, 3],  # week 17
        [5, 4, None, 2, 1],  # week 18
    ],
    (18, 6): [
        [6, 5, 4, 3, 2, 1],  # week 1
        [5, 4, 6, 2, 1, 3],  # week 2
        [4, 3, 2, 1, 6, 5],  # week 3
        [3, 6, 1, 5, 4, 2],  # week 4
        [2, 1, 5, 6, 3, 4],  # week 5
        [6, 5, 4, 3, 2, 1],  # week 6
        [None, None, None, None, None, None],  # week 7
        [5, 4, 6, 2, 1, 3],  # week 8
        [4, 3, 2, 1, 6, 5],  # week 9
        [3, 6, 1, 5, 4, 2],  # week 10
        [2, 1, 5, 6, 3, 4],  # week 11
        [None, None, None, None, None, None],  # week 12
        [6, 5, 4, 3, 2, 1],  # week 13
        [5, 4, 6, 2, 1, 3],  # week 14
        [4, 3, 2, 1, 6, 5],  # week 15
        [3, 6, 1, 5, 4, 2],  # week 16
        [2, 1, 5, 6, 3, 4],  # week 17
        [6, 5, 4, 3, 2, 1],  # week 18
    ],
    (18, 7): [
        [6, 5, 4, 3, 2, 1, None],  # week 1
        [5, 4, 7, 2, 1, None, 3],  # week 2
        [4, 3, 2, 1, None, 7, 6],  # week 3
        [3, 7, 1, None, 6, 5, 2],  # week 4
        [2, 1, None, 6, 7, 4, 5],  # week 5
        [7, None, 6, 5, 4, 3, 1],  # week 6
        [None, 6, 5, 7, 3, 2, 4],  # week 7
        [5, 6, 7, 5, 1, 2, 3],  # week 8 (extra: 5 vs 4)
        [4, 3, 2, 1, 7, 1, 5],  # week 9 (extra: 1 vs 6)
        [7, 4, 6, 2, None, 3, 1],  # week 10
        [None, 7, 4, 3, 6, 5, 2],  # week 11
        [2, 1, None, 6, 7, 4, 5],  # week 12
        [7, None, 6, 5, 4, 3, 1],  # week 13
        [None, 6, 5, 7, 3, 2, 4],  # week 14
        [6, 5, 4, 3, 2, 1, None],  # week 15
        [5, 4, 7, 2, 1, None, 3],  # week 16
        [4, 3, 2, 1, None, 7, 6],  # week 17
        [3, 7, 1, None, 6, 5, 2],  # week 18
    ],
    (18, 8): [
        [8, 7, 6, 5, 4, 3, 2, 1],  # week 1
        [7, 6, 5, 8, 3, 2, 1, 4],  # week 2
        [6, 5, 4, 3, 2, 1, 8, 7],  # week 3
        [5, 4, 8, 2, 1, 7, 6, 3],  # week 4
        [4, 3, 2, 1, 7, 8, 5, 6],  # week 5
        [3, 8, 1, 7, 6, 5, 4, 2],  # week 6
        [None, None, None, None, None, None, None, None],  # week 7
        [2, 1, 7, 6, 8, 4, 3, 5],  # week 8
        [8, 7, 6, 5, 4, 3, 2, 1],  # week 9
        [7, 6, 5, 8, 3, 2, 1, 4],  # week 10
        [6, 5, 4, 3, 2, 1, 8, 7],  # week 11
        [None, None, None, None, None, None, None, None],  # week 12
        [5, 4, 8, 2, 1, 7, 6, 3],  # week 13
        [4, 3, 2, 1, 7, 8, 5, 6],  # week 14
        [3, 8, 1, 7, 6, 5, 4, 2],  # week 15
        [2, 1, 7, 6, 8, 4, 3, 5],  # week 16
        [8, 7, 6, 5, 4, 3, 2, 1],  # week 17
        [7, 6, 5, 8, 3, 2, 1, 4],  # week 18
    ],
    (18, 9): [
        [None, 9, 8, 7, 6, 5, 4, 3, 2],  # week 1
        [9, None, 7, 6, 8, 4, 3, 5, 1],  # week 2
        [8, 7, None, 5, 4, 9, 2, 1, 6],  # week 3
        [7, 6, 5, None, 3, 2, 1, 9, 8],  # week 4
        [6, 8, 4, 3, None, 1, 9, 2, 7],  # week 5
        [5, 4, 9, 2, 1, None, 8, 7, 3],  # week 6
        [4, 3, 2, 1, 9, 8, None, 6, 5],  # week 7
        [3, 5, 1, 9, 2, 7, 6, None, 4],  # week 8
        [2, 1, 6, 8, 7, 3, 5, 4, None],  # week 9
        [None, 9, 8, 7, 6, 5, 4, 3, 2],  # week 10
        [9, None, 7, 6, 8, 4, 3, 5, 1],  # week 11
        [8, 7, None, 5, 4, 9, 2, 1, 6],  # week 12
        [7, 6, 5, None, 3, 2, 1, 9, 8],  # week 13
        [6, 8, 4, 3, None, 1, 9, 2, 7],  # week 14
        [5, 4, 9, 2, 1, None, 8, 7, 3],  # week 15
        [4, 3, 2, 1, 9, 8, None, 6, 5],  # week 16
        [3, 5, 1, 9, 2, 7, 6, None, 4],  # week 17
        [2, 1, 6, 8, 7, 3, 5, 4, None],  # week 18
    ],
    (18, 10): [
        [10, 9, 8, 7, 6, 5, 4, 3, 2, 1],  # week 1
        [9, 8, 7, 6, 10, 4, 3, 2, 1, 5],  # week 2
        [8, 7, 6, 5, 4, 3, 2, 1, 10, 9],  # week 3
        [7, 6, 5, 10, 3, 2, 1, 9, 8, 4],  # week 4
        [6, 5, 4, 3, 2, 1, 9, 10, 7, 8],  # week 5
        [5, 4, 10, 2, 1, 9, 8, 7, 6, 3],  # week 6
        [None, None, None, None, None, None, None, None, None, None],  # week 7
        [4, 3, 2, 1, 9, 8, 10, 6, 5, 7],  # week 8
        [3, 10, 1, 9, 8, 7, 6, 5, 4, 2],  # week 9
        [2, 1, 9, 8, 7, 10, 5, 4, 3, 6],  # week 10
        [10, 9, 8, 7, 6, 5, 4, 3, 2, 1],  # week 11
        [None, None, None, None, None, None, None, None, None, None],  # week 12
        [9, 8, 7, 6, 10, 4, 3, 2, 1, 5],  # week 13
        [8, 7, 6, 5, 4, 3, 2, 1, 10, 9],  # week 14
        [7, 6, 5, 10, 3, 2, 1, 9, 8, 4],  # week 15
        [6, 5, 4, 3, 2, 1, 9, 10, 7, 8],  # week 16
        [5, 4, 10, 2, 1, 9, 8, 7, 6, 3],  # week 17
        [4, 3, 2, 1, 9, 8, 10, 6, 5, 7],  # week 18
    ],
    (18, 11): [
        [11, 10, 9, 8, 7, None, 5, 4, 3, 2, 1],  # week 1
        [None, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2],  # week 2
        [2, 1, 11, 10, 9, 8, None, 6, 5, 4, 3],  # week 3
        [3, None, 1, 11, 10, 9, 8, 7, 6, 5, 4],  # week 4
        [4, 3, 2, 1, 11, 10, 9, None, 7, 6, 5],  # week 5
        [5, 4, None, 2, 1, 11, 10, 9, 8, 7, 6],  # week 6
        [6, 5, 4, 3, 2, 1, 11, 10, None, 8, 7],  # week 7
        [7, 6, 5, None, 3, 2, 1, 11, 10, 9, 8],  # week 8
        [8, 7, 6, 5, 4, 3, 2, 1, 11, None, 9],  # week 9
        [9, 8, 7, 6, None, 4, 3, 2, 1, 11, 10],  # week 10
        [10, 9, 8, 7, 6, 5, 4, 3, 2, 1, None],  # week 11
        [11, 10, 9, 8, 7, None, 5, 4, 3, 2, 1],  # week 12
        [None, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2],  # week 13
        [2, 1, 11, None, 9, 8, None, 6, 5, None, 3],  # week 14
        [3, None, 1, 11, 10, 9, 8, 7, 6, 5, 4],  # week 15
        [4, 3, 2, 1, None, 10, 9, None, 7, 6, None],  # week 16
        [5, 4, None, 2, 1, 11, 10, 9, 8, 7, 6],  # week 17
        [6, 5, 4, 3, 2, 1, 11, 10, None, 8, 7],  # week 18
    ],
}


def initialize_schedule(
    session: Session,
    flight_id: int,
    bye_weeks_by_team: dict[int, int] | None = None,
    dry_run: bool = False,
    force: bool = False,
) -> list[list[int | None]]:
    """Creates the flight's matches from its predefined schedule.

    Honors bye-week requests where possible. With dry_run, nothing is saved;
    with force, matches are added even if some exist (existing pairings are
    skipped). Returns the matchup matrix used.
    """
    flight_db = db_flights.get_by_id(session, flight_id)
    if flight_db is None:
        raise NotFoundError(f"Unable to find flight with id={flight_id}")

    logger.info(
        f"Initializing matches for flight: '{flight_db.name} ({flight_db.year})'"
    )
    if dry_run:
        logger.info("NOTE: Dry-run, won't commit changes to database!")

    flight_team_links_db = db_flights.get_team_links(session, flight_db.id)
    if not flight_team_links_db:
        raise ValidationError(
            f"Unable to find teams in flight: {flight_db.name} ({flight_db.year})"
        )

    team_ids = [link.team_id for link in flight_team_links_db]

    existing_matches = db_matches.get_matches_for_flight(session, flight_id)
    if not force and len(existing_matches) > 0:
        raise ConflictError(
            f"Matches already exist for flight: '{flight_db.name} ({flight_db.year})' "
            f"(id={flight_id})"
        )

    # TODO: Implement other team-number/week-number schedules as needed
    schedule = MATCHUP_MATRICES.get((flight_db.weeks, len(team_ids)))
    if schedule is None:
        raise ValidationError(
            f"No pre-defined {flight_db.weeks}-week matchup matrix for {len(team_ids)} teams"
        )
    matchup_matrix = [list(week) for week in schedule]

    # Account for bye week preferences (if possible)
    if bye_weeks_by_team is not None:
        for team_id, bye_week in bye_weeks_by_team.items():
            if team_id not in team_ids:
                raise ValidationError(
                    f"Team id '{team_id}' not valid for flight id '{flight_id}'"
                )
            logger.info(f"Team '{team_id}' requested bye week '{bye_week}'")

            team_idx = team_ids.index(team_id)

            week_matchups = matchup_matrix[bye_week - 1]
            team_idxs_with_bye = [
                idx for idx in range(len(week_matchups)) if week_matchups[idx] is None
            ]

            if len(team_idxs_with_bye) == 0:
                raise ValidationError(
                    f"Unable to meet requested bye week for team '{team_id}' - "
                    f"no byes on week '{bye_week}'!"
                )

            if team_idx in team_idxs_with_bye:
                logger.info(f"Team '{team_id}' already has bye on week '{bye_week}'!")
                continue

            # TODO: Improve bye week request clashing checks and multiple bye team options
            # Right now this just forces the first swap!
            old_team_id = team_ids[team_idxs_with_bye[0]]
            team_ids[team_idxs_with_bye[0]] = team_id
            team_ids[team_idx] = old_team_id
            logger.info(
                f"Swapped teams '{team_id}' and '{old_team_id}' "
                f"to meet bye week '{bye_week}' request"
            )

    # Create matches and add to database
    for week_idx, week_matchups in enumerate(matchup_matrix):
        week = week_idx + 1
        for team_idx, team_id in enumerate(team_ids):
            if week_matchups[team_idx]:  # check for byes
                opponent_team_id = team_ids[week_matchups[team_idx] - 1]
                match_db = db_matches.find_match_between(
                    session,
                    flight_id=flight_db.id,
                    week=week,
                    team_id=team_id,
                    opponent_team_id=opponent_team_id,
                )
                if not match_db:
                    logger.info(
                        f"Adding match: week={week}, home_team_id={team_id}, "
                        f"away_team_id={opponent_team_id}"
                    )
                    if not dry_run:
                        # Flushed matches are visible to find_match_between, so
                        # the reverse pairing isn't added again
                        db_matches.create_match(
                            session,
                            MatchCreate(
                                flight_id=flight_db.id,
                                week=week,
                                home_team_id=team_id,
                                away_team_id=opponent_team_id,
                            ),
                        )

    if not dry_run:
        session.commit()  # save the whole schedule at once

    logger.info(
        f"Completed match initialization for flight: '{flight_db.name} ({flight_db.year})'"
    )
    return matchup_matrix


def get_statistics(session: Session, flight_id: int) -> FlightStatistics:
    """Per-golfer scoring and points won over the flight's match rounds, sorted
    by average gross score."""
    match_rounds = db_flights.get_match_rounds(session, flight_id)
    holes = db_rounds.get_hole_results_by_round(
        session, [rnd.id for _, rnd, _, _ in match_rounds]
    )

    golfer_stats: dict[int, FlightGolferStatistics] = {}
    for match, rnd, golfer, team_link in match_rounds:
        if golfer.id not in golfer_stats:
            golfer_stats[golfer.id] = FlightGolferStatistics(
                golfer_id=golfer.id,
                golfer_name=golfer.name,
                golfer_team_id=team_link.team_id,
                golfer_team_role=team_link.role,
            )
        stats = golfer_stats[golfer.id]

        stats.num_matches += 1
        points_won = 0
        if stats.golfer_team_id == match.home_team_id:
            points_won = match.home_score
        elif stats.golfer_team_id == match.away_team_id:
            points_won = match.away_score
        stats.points_won += points_won
        stats.avg_points_won += (points_won - stats.avg_points_won) / stats.num_matches

        add_round(stats, holes.get(rnd.id, []))

    golfers = sorted(golfer_stats.values(), key=lambda g: g.gross_scoring.avg_score)
    return FlightStatistics(flight_id=flight_id, golfers=golfers)
