"""Match rules: scheduling single matches and posting match rounds."""

from datetime import datetime, timezone

from sqlmodel import Session

from app.database import courses as db_courses
from app.database import flights as db_flights
from app.database import golfers as db_golfers
from app.database import matches as db_matches
from app.database import rounds as db_rounds
from app.database import teams as db_teams
from app.exceptions import NotAcceptableError, NotFoundError, ValidationError
from app.models.hole_result import HoleResult
from app.models.match import Match, MatchCreate, MatchData, MatchInput, MatchUpdate
from app.models.round import Round, RoundType, ScoringType
from app.services import rounds as rounds_service
from app.utilities.apl_handicap_system import APLHandicapSystem


def get_match_data(session: Session, match_id: int) -> MatchData:
    """Raises NotFoundError if the match doesn't exist."""
    matches = db_matches.get_matches_by_ids(session=session, match_ids=(match_id,))
    if len(matches) != 1:
        raise NotFoundError("Match not found")
    return matches[0]


def create_match(session: Session, match: MatchCreate) -> Match:
    """Validates and saves a match between two teams in a flight week."""
    flight = db_flights.get_by_id(session=session, flight_id=match.flight_id)
    if flight is None:
        raise NotFoundError(f"Unable to find flight with id: {match.flight_id}")
    if match.week > flight.weeks:
        raise ValidationError(
            f"Unable to create match on week '{match.week}' "
            f"for flight with '{flight.weeks}' weeks"
        )
    if db_teams.get_by_id(session=session, team_id=match.home_team_id) is None:
        raise NotFoundError(f"Unable to find home team with id: {match.home_team_id}")
    if db_teams.get_by_id(session=session, team_id=match.away_team_id) is None:
        raise NotFoundError(f"Unable to find away team with id: {match.away_team_id}")

    match_db = db_matches.create_match(session, match)
    session.commit()
    session.refresh(match_db)
    return match_db


def update_match(session: Session, match_id: int, match: MatchUpdate) -> Match:
    """Raises NotFoundError if the match doesn't exist."""
    match_db = db_matches.update_match(session, match_id, match)
    if match_db is None:
        raise NotFoundError("Match not found")
    session.commit()
    session.refresh(match_db)
    return match_db


def delete_match(session: Session, match_id: int) -> None:
    """Raises NotFoundError if the match doesn't exist."""
    if db_matches.delete_match(session, match_id) is None:
        raise NotFoundError("Match not found")
    session.commit()
    # TODO: Delete related resources (match-round-links)


def post_rounds(
    session: Session, match_input: MatchInput, *, allow_locked_flight: bool = False
) -> MatchData:
    """Saves the match's rounds with their hole results, and the match score.

    Everything is committed together, so a missing record leaves nothing
    behind. Raises NotFoundError for a missing record, ValidationError if the
    flight or a round's team isn't the match's, and NotAcceptableError if the
    week doesn't match, rounds were already submitted, or the flight is locked
    (unless allow_locked_flight, for an admin correcting scores).
    """
    ahs = APLHandicapSystem()

    match_db = db_matches.get_match(session, match_input.match_id)
    if not match_db:
        raise NotFoundError(f"Match (id={match_input.match_id}) not found")
    if match_db.week != match_input.week:
        raise NotAcceptableError(
            f"Match input (week={match_input.week}) does not match database "
            f"(week={match_db.week})"
        )

    flight_db = db_flights.get_by_id(session, match_input.flight_id)
    if not flight_db:
        raise NotFoundError(f"Flight (id={match_input.flight_id}) not found")
    if flight_db.id != match_db.flight_id:
        raise ValidationError(
            f"Match (id={match_db.id}) is not in flight (id={flight_db.id})"
        )
    if flight_db.locked and not allow_locked_flight:
        raise NotAcceptableError(
            f"Flight '{flight_db.name} ({flight_db.year})' is locked"
        )

    if len(db_rounds.find_match_rounds(session, match_input.match_id)) > 0:
        raise NotAcceptableError(
            f"Rounds already submitted for match (id={match_input.match_id})"
        )

    for round_input in match_input.rounds:
        golfers_db = []
        for golfer_id in round_input.golfer_ids:
            golfer_db = db_golfers.get_by_id(session, golfer_id)
            if not golfer_db:
                raise NotFoundError(f"Golfer (id={golfer_id}) not found")
            golfers_db.append(golfer_db)

        team_db = db_teams.get_by_id(session, round_input.team_id)
        if not team_db:
            raise NotFoundError(f"Team (id={round_input.team_id}) not found")
        if team_db.id not in (match_db.home_team_id, match_db.away_team_id):
            raise ValidationError(
                f"Team (id={team_db.id}) is not playing in match (id={match_db.id})"
            )

        tee_db = db_courses.get_tee(session, round_input.tee_id)
        if not tee_db:
            raise NotFoundError(f"Tee (id={round_input.tee_id}) not found")

        round_db = db_rounds.create_round(
            session,
            Round(
                tee_id=tee_db.id,
                type=RoundType.FLIGHT,
                scoring_type=ScoringType.INDIVIDUAL,
                date_played=match_input.date_played,
                date_updated=datetime.now(timezone.utc),
            ),
        )

        db_rounds.add_round_to_match(
            session, match_id=match_db.id, round_id=round_db.id, team_id=team_db.id
        )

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
                raise NotFoundError(f"Hole (id={hole_result_input.hole_id}) not found")

            score = rounds_service.score_hole(
                ahs,
                par=hole_db.par,
                stroke_index=hole_db.stroke_index,
                gross_score=hole_result_input.gross_score,
                playing_handicap=round_input.golfer_playing_handicap,
            )
            db_rounds.add_hole_result(
                session,
                HoleResult(
                    round_id=round_db.id,
                    hole_id=hole_result_input.hole_id,
                    gross_score=hole_result_input.gross_score,
                    handicap_strokes=score.handicap_strokes,
                    adjusted_gross_score=score.adjusted_gross_score,
                    net_score=score.net_score,
                ),
            )

    db_matches.update_match(
        session,
        match_db.id,
        MatchUpdate(
            home_score=match_input.home_score, away_score=match_input.away_score
        ),
    )

    # Commit all rounds and the match score together
    session.commit()
    return get_match_data(session, match_input.match_id)
