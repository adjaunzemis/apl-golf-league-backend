"""Season rules: managing seasons and compiling season statistics."""

from datetime import datetime, timedelta, timezone

import numpy as np
from loguru import logger
from sqlmodel import Session

from app.database import golfers as db_golfers
from app.database import handicaps as db_handicaps
from app.database import seasons as db_seasons
from app.exceptions import ConflictError, NotFoundError
from app.models.golfer import Golfer
from app.models.round import RoundSummary, RoundType
from app.models.season import GolferSeasonStatistics, Season, SeasonCreate
from app.services.handicaps import get_handicap_index_data


def get_rounds_for_golfer(*, session: Session, year: int, golfer_db: Golfer):
    """
    Gets all rounds played by the given golfer in the given year.
    """
    rounds_db = db_handicaps.get_rounds_in_scoring_record(
        session=session,
        golfer_id=golfer_db.id,
        min_date=datetime(year, 1, 1, tzinfo=timezone.utc),
        max_date=datetime(year + 1, 1, 1, tzinfo=timezone.utc),
        limit=None,
        use_legacy_handicapping=False,
    )
    if (rounds_db is None) or (len(rounds_db) == 0):
        return None
    return rounds_db


def filter_rounds(
    *,
    rounds_db: list[RoundSummary],
    include_tournaments: bool = False,
    include_playoffs: bool = False,
    playoffs_start_date: datetime,
):
    """
    Filters rounds to those to be used for statistics.
    """
    flight_rounds_db = [
        round_db
        for round_db in rounds_db
        if round_db.round_type == RoundType.FLIGHT
        and round_db.date_played < playoffs_start_date
    ]
    filtered_rounds_db = flight_rounds_db

    tournament_rounds_db = [
        round_db
        for round_db in rounds_db
        if round_db.round_type == RoundType.TOURNAMENT
    ]
    if include_tournaments:
        filtered_rounds_db.extend(tournament_rounds_db)

    playoff_rounds_db = [
        round_db
        for round_db in rounds_db
        if round_db.round_type == RoundType.PLAYOFF
        or (
            round_db.round_type == RoundType.FLIGHT
            and round_db.date_played >= playoffs_start_date
        )
    ]
    if include_playoffs:
        filtered_rounds_db.extend(playoff_rounds_db)

    logger.info(
        f"Flights: {len(flight_rounds_db)}, Tournaments: {len(tournament_rounds_db)}, Playoffs: {len(playoff_rounds_db)}"
    )
    if (not filtered_rounds_db) or (len(filtered_rounds_db) == 0):
        return None
    return filtered_rounds_db


def compile_season_statistics(*, session: Session, year: int):
    logger.info(f"Compiling season statistics for {year}")

    start_date = datetime(year, 4, 21, tzinfo=timezone.utc)  # TODO: un-hardcode
    stop_date = datetime(year, 9, 1, tzinfo=timezone.utc)  # TODO: un-hardcode
    logger.info(f"Date range: {start_date} - {stop_date}")

    # Get all rounds played by each golfer in the given year
    rounds = {}  # TODO: assign data model or remove
    stats: dict[int, GolferSeasonStatistics] = {}
    golfers_db = db_golfers.get_all(session)
    for golfer_db in golfers_db:
        rounds_db = get_rounds_for_golfer(
            session=session, year=year, golfer_db=golfer_db
        )
        if rounds_db:
            logger.info(
                f"Golfer '{golfer_db.name}' (id={golfer_db.id}) played {len(rounds_db)} rounds in {year}"
            )

            # Compile round summary data
            for round_db in rounds_db:
                if round_db.round_type != RoundType.QUALIFYING:
                    rounds[len(rounds)] = {
                        "golfer_id": golfer_db.id,
                        "golfer_name": golfer_db.name,
                        "golfer_playing_handicap": round_db.golfer_playing_handicap,
                        "round_type": round_db.round_type,
                        "round_date": round_db.date_played,
                        "course_name": round_db.course_name,
                        "track_name": round_db.track_name,
                        "tee_name": round_db.tee_name,
                        "tee_par": round_db.tee_par,
                        "tee_rating": round(round_db.tee_rating, 2),
                        "tee_slope": round_db.tee_slope,
                        "gross_score": round_db.gross_score,
                        "gross_to_par": round_db.gross_score - round_db.tee_par,
                        "gross_differential": round(round_db.score_differential, 3),
                        "net_score": round_db.net_score,
                        "net_to_par": round_db.net_score - round_db.tee_par,
                        "net_differential": round(
                            round_db.score_differential
                            - round_db.golfer_playing_handicap,
                            3,
                        ),
                    }

            # Filter to statistics-relevant rounds (exclude tournaments and playoffs)
            filtered_rounds_db = filter_rounds(
                rounds_db=rounds_db, playoffs_start_date=stop_date
            )
            if filtered_rounds_db:
                logger.info(
                    f"Compiling statistics using {len(filtered_rounds_db)} rounds"
                )

                # Determine golfer starting handicap index
                golfer_starting_handicap = get_handicap_index_data(
                    session=session,
                    golfer_id=golfer_db.id,
                    min_date=datetime(year - 2, 1, 1, tzinfo=timezone.utc),
                    max_date=start_date,
                    limit=10,
                    include_rounds=True,
                )

                if golfer_starting_handicap.active_handicap_index is None:
                    # Check for qualifying scores entered after season start
                    logger.warning("Expanding starting handicap search into season")
                    first_round = sorted(
                        filtered_rounds_db, key=lambda r: r.date_played
                    )[0]
                    golfer_starting_handicap = get_handicap_index_data(
                        session=session,
                        golfer_id=golfer_db.id,
                        min_date=datetime(year - 2, 1, 1, tzinfo=timezone.utc),
                        max_date=(first_round.date_played - timedelta(days=1)),
                        limit=10,
                        include_rounds=True,
                    )

                    if golfer_starting_handicap.active_handicap_index is None:
                        logger.warning(
                            "No starting handicap found - using first playing handicap to calculate"
                        )
                        golfer_starting_handicap.active_handicap_index = (
                            first_round.golfer_playing_handicap
                            - (first_round.tee_rating - first_round.tee_par)
                        ) / (first_round.tee_slope / 113)

                # Determine golfer current/ending handicap index
                golfer_current_handicap = get_handicap_index_data(
                    session=session,
                    golfer_id=golfer_db.id,
                    min_date=datetime(year - 2, 1, 1, tzinfo=timezone.utc),
                    max_date=datetime.now(timezone.utc),
                    limit=10,
                    include_rounds=True,
                )

                # Compile golfer season statistics
                stats[len(stats)] = GolferSeasonStatistics(
                    golfer_id=golfer_db.id,
                    name=golfer_db.name,
                    starting_handicap_index=round(
                        golfer_starting_handicap.active_handicap_index, 1
                    ),
                    current_handicap_index=round(
                        golfer_current_handicap.active_handicap_index, 1
                    ),
                    rounds_played=len(filtered_rounds_db),
                    avg_gross_to_par=round(
                        np.mean(
                            [
                                (round_db.gross_score - round_db.tee_par)
                                for round_db in filtered_rounds_db
                            ]
                        ),
                        3,
                    ),
                    avg_gross_differential=round(
                        np.mean(
                            [
                                round_db.score_differential
                                for round_db in filtered_rounds_db
                            ]
                        ),
                        3,
                    ),
                    avg_net_to_par=round(
                        np.mean(
                            [
                                (round_db.net_score - round_db.tee_par)
                                for round_db in filtered_rounds_db
                            ]
                        ),
                        3,
                    ),
                    avg_net_differential=round(
                        np.mean(
                            [
                                (
                                    round_db.score_differential
                                    - round_db.golfer_playing_handicap
                                )
                                for round_db in filtered_rounds_db
                            ]
                        ),
                        3,
                    ),
                )

    return stats


def create_season(session: Session, new_season: SeasonCreate) -> Season:
    """Raises ConflictError if a season for that year already exists."""
    season_db = db_seasons.create_season(session, new_season)
    if season_db is None:
        raise ConflictError(f"Season {new_season.year} already exists")
    session.commit()
    session.refresh(season_db)
    return season_db


def set_active_season(session: Session, year: int) -> Season:
    """Makes the season the only active one. Raises NotFoundError if it doesn't
    exist."""
    season_db = db_seasons.set_active_season(session, year)
    if season_db is None:
        raise NotFoundError("Season not found")
    session.commit()
    session.refresh(season_db)
    return season_db


def delete_season(session: Session, year: int) -> Season:
    """Raises NotFoundError if the season doesn't exist and ConflictError if
    it's the active season."""
    existing = db_seasons.get_season_by_year(session, year)
    if existing is None:
        raise NotFoundError("Season not found")
    if existing.is_active:
        raise ConflictError(f"Season {year} is active and can't be deleted")
    season_db = db_seasons.delete_season(session, year)
    session.commit()
    return season_db
