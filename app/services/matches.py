"""Match rules: scheduling single matches and posting match rounds."""

from dataclasses import dataclass
from datetime import datetime, timezone

from loguru import logger
from sqlmodel import Session

from app.database import courses as db_courses
from app.database import flights as db_flights
from app.database import golfers as db_golfers
from app.database import matches as db_matches
from app.database import rounds as db_rounds
from app.database import teams as db_teams
from app.exceptions import ConflictError, NotFoundError, ValidationError
from app.models.golfer import Golfer
from app.models.hole import Hole
from app.models.hole_result import HoleResult, HoleResultValidationRequest
from app.models.match import (
    Match,
    MatchCreate,
    MatchData,
    MatchDataWithCount,
    MatchHoleWinner,
    MatchInput,
    MatchUpdate,
)
from app.models.round import (
    Round,
    RoundInput,
    RoundType,
    RoundValidationRequest,
    RoundValidationResponse,
    ScoringType,
)
from app.models.team import Team
from app.models.tee import Tee
from app.services import handicaps as handicaps_service
from app.services import rounds as rounds_service
from app.services import scoring as scoring_service
from app.utilities.handicap_systems import get_handicap_system_for_year


def get_match_data(session: Session, match_id: int) -> MatchData:
    """The match with its rounds and results. Raises NotFoundError if the match
    doesn't exist."""
    matches = db_matches.get_matches_by_ids(session=session, match_ids=(match_id,))
    if len(matches) != 1:
        raise NotFoundError("Match not found")
    return with_results(matches[0])


def get_matches(
    session: Session, team_id: int | None, offset: int, limit: int
) -> MatchDataWithCount:
    """A page of matches, optionally for one team, with rounds and results."""
    match_ids = db_matches.get_match_ids(
        session, team_id=team_id, offset=offset, limit=limit
    )
    return MatchDataWithCount(
        num_matches=len(match_ids),
        matches=[
            with_results(match)
            for match in db_matches.get_matches_by_ids(session, match_ids=match_ids)
        ],
    )


def with_results(match: MatchData) -> MatchData:
    """The match with its hole results (from the stored rounds) and its winner,
    the team with more points (#435). Ties are allowed."""
    scored = scoring_service.score_stored_match(match)
    winner = None
    winner_team_id = None
    if match.home_score is not None and match.away_score is not None:
        if match.home_score > match.away_score:
            winner, winner_team_id = MatchHoleWinner.HOME, match.home_team_id
        elif match.away_score > match.home_score:
            winner, winner_team_id = MatchHoleWinner.AWAY, match.away_team_id
        else:
            winner = MatchHoleWinner.TIE
    return match.model_copy(
        update={
            "hole_results": [] if scored is None else scored[0],
            "winner": winner,
            "winner_team_id": winner_team_id,
        }
    )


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


@dataclass(frozen=True)
class _ScoredRound:
    """A submitted round, its records and how it scores, before anything is
    written."""

    round_input: RoundInput
    team_db: Team
    golfers_db: list[Golfer]
    tee_db: Tee
    holes_db: list[Hole]  # in the order submitted
    playing_handicap: int
    scored: RoundValidationResponse


def _get_match_for_input(session: Session, match_input: MatchInput) -> Match:
    """The match the input is for, after checking its week and flight."""
    match_db = db_matches.get_match(session, match_input.match_id)
    if not match_db:
        raise NotFoundError(f"Match (id={match_input.match_id}) not found")
    if match_db.week != match_input.week:
        raise ValidationError(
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
    return match_db


def _score_rounds(
    session: Session, match_db: Match, match_input: MatchInput
) -> list[_ScoredRound]:
    """Looks up each round's records, computes its playing handicap and scores
    its holes. Writes nothing. Raises NotFoundError for a missing record and
    ValidationError for a team that isn't playing in the match; invalid hole
    scores are reported in each round's `scored`, not raised."""
    scored_rounds = []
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
        playing_handicap = _playing_handicap(
            session, match_db, match_input, round_input, golfers_db, tee_db
        )

        holes_db = []
        for hole_result_input in round_input.holes:
            hole_db = db_courses.get_hole(session, hole_result_input.hole_id)
            if not hole_db:
                raise NotFoundError(f"Hole (id={hole_result_input.hole_id}) not found")
            holes_db.append(hole_db)

        scored = scoring_service.validate_round(
            RoundValidationRequest(
                date_played=match_input.date_played,
                course_handicap=playing_handicap,
                holes=sorted(
                    (
                        HoleResultValidationRequest(
                            number=hole_db.number,
                            par=hole_db.par,
                            stroke_index=hole_db.stroke_index,
                            gross_score=hole_input.gross_score,
                        )
                        for hole_db, hole_input in zip(
                            holes_db, round_input.holes, strict=True
                        )
                    ),
                    key=lambda h: h.number,
                ),
            )
        )
        scored_rounds.append(
            _ScoredRound(
                round_input=round_input,
                team_db=team_db,
                golfers_db=golfers_db,
                tee_db=tee_db,
                holes_db=holes_db,
                playing_handicap=playing_handicap,
                scored=scored,
            )
        )
    return scored_rounds


def post_rounds(
    session: Session, match_input: MatchInput, *, allow_locked_flight: bool = False
) -> MatchData:
    """Saves the match's rounds with their hole results, and the match score.

    Playing handicaps (#433) and match points (#434) are computed on the
    server. Values the client still sends are ignored; a difference from the
    computed value is logged, until clients stop sending them. Everything is
    checked before anything is written, and committed together. Raises
    NotFoundError for a missing record, ValidationError if the week, the
    flight or a round's team isn't the match's, or a hole score is outside 1
    to the maximum strokes, and ConflictError if rounds were already submitted
    or the flight is locked (unless allow_locked_flight, for an admin
    correcting scores).
    """
    match_db = _get_match_for_input(session, match_input)
    flight_db = db_flights.get_by_id(session, match_db.flight_id)
    if flight_db.locked and not allow_locked_flight:
        raise ConflictError(f"Flight '{flight_db.name} ({flight_db.year})' is locked")
    if len(db_rounds.find_match_rounds(session, match_input.match_id)) > 0:
        raise ConflictError(
            f"Rounds already submitted for match (id={match_input.match_id})"
        )

    scored_rounds = _score_rounds(session, match_db, match_input)
    for scored_round in scored_rounds:
        if not scored_round.scored.is_valid:
            raise ValidationError(
                _invalid_scores_message(scored_round.golfers_db, scored_round.scored)
            )
    home_score, away_score = _match_points(
        match_db,
        match_input,
        [(r.team_db.id, r.scored) for r in scored_rounds],
    )

    ahs = get_handicap_system_for_year(match_input.date_played.year)
    for scored_round in scored_rounds:
        round_db = db_rounds.create_round(
            session,
            Round(
                tee_id=scored_round.tee_db.id,
                type=RoundType.FLIGHT,
                scoring_type=ScoringType.INDIVIDUAL,
                date_played=match_input.date_played,
                date_updated=datetime.now(timezone.utc),
            ),
        )
        db_rounds.add_round_to_match(
            session,
            match_id=match_db.id,
            round_id=round_db.id,
            team_id=scored_round.team_db.id,
        )
        for golfer_db in scored_round.golfers_db:
            db_rounds.add_round_golfer(
                session,
                round_id=round_db.id,
                golfer_id=golfer_db.id,
                playing_handicap=scored_round.playing_handicap,
            )
        for hole_db, hole_input in zip(
            scored_round.holes_db, scored_round.round_input.holes, strict=True
        ):
            score = rounds_service.score_hole(
                ahs,
                par=hole_db.par,
                stroke_index=hole_db.stroke_index,
                gross_score=hole_input.gross_score,
                playing_handicap=scored_round.playing_handicap,
            )
            db_rounds.add_hole_result(
                session,
                HoleResult(
                    round_id=round_db.id,
                    hole_id=hole_db.id,
                    gross_score=hole_input.gross_score,
                    handicap_strokes=score.handicap_strokes,
                    adjusted_gross_score=score.adjusted_gross_score,
                    net_score=score.net_score,
                ),
            )

    db_matches.update_match(
        session,
        match_db.id,
        MatchUpdate(home_score=home_score, away_score=away_score),
    )

    # Commit all rounds and the match score together
    session.commit()
    return get_match_data(session, match_input.match_id)


def _invalid_scores_message(
    golfers_db: list[Golfer], round_scored: RoundValidationResponse
) -> str:
    holes = ", ".join(
        f"hole {hole.number} ({hole.gross_score}, allowed 1-{hole.max_gross_score})"
        for hole in round_scored.holes
        if not hole.is_valid
    )
    names = " and ".join(golfer_db.name for golfer_db in golfers_db)
    return f"Invalid scores for {names}: {holes}"


def _match_points(
    match_db: Match,
    match_input: MatchInput,
    scored_rounds: list[tuple[int, RoundValidationResponse]],
) -> tuple[float | None, float | None]:
    """The match points from its rounds, or the submitted points if the rounds
    can't be scored as a match (a team without rounds, or rounds with different
    numbers of holes)."""
    home_rounds = [
        r for team_id, r in scored_rounds if team_id == match_db.home_team_id
    ]
    away_rounds = [
        r for team_id, r in scored_rounds if team_id == match_db.away_team_id
    ]
    hole_counts = {len(r.holes) for r in home_rounds + away_rounds}
    if not home_rounds or not away_rounds or len(hole_counts) != 1 or 0 in hole_counts:
        if match_input.home_score is None or match_input.away_score is None:
            raise ValidationError(
                "Cannot compute match points: both teams need rounds with the same "
                "holes"
            )
        logger.warning(
            f"Match (id={match_db.id}): rounds can't be scored as a match, keeping "
            f"the submitted points {match_input.home_score}-{match_input.away_score}"
        )
        return match_input.home_score, match_input.away_score

    _, home_score, away_score = scoring_service.compute_match_results(
        home_team_rounds=home_rounds,
        away_team_rounds=away_rounds,
        date_played=match_input.date_played,
    )
    submitted = (match_input.home_score, match_input.away_score)
    if submitted != (None, None) and submitted != (home_score, away_score):
        logger.warning(
            f"Match (id={match_db.id}): submitted points {submitted[0]}-{submitted[1]} "
            f"differ from computed {home_score}-{away_score}; saving computed"
        )
    return home_score, away_score


def _playing_handicap(
    session: Session,
    match_db: Match,
    match_input: MatchInput,
    round_input: RoundInput,
    golfers_db: list[Golfer],
    tee_db: Tee,
) -> int:
    """The playing handicap for a round (#433): computed from the golfer's
    handicap index and the tee. The submitted one is kept only if it can't be
    computed (a round for more than one golfer, or no established index)."""
    submitted = round_input.golfer_playing_handicap
    if len(golfers_db) != 1:
        return submitted
    holes = db_courses.get_holes_by_tee_id(session, tee_db.id)
    computed = handicaps_service.playing_handicap_on_tee(
        golfers_db[0], tee_db, holes, match_input.date_played
    )
    if computed is None:
        logger.warning(
            f"Match (id={match_db.id}): '{golfers_db[0].name}' has no handicap "
            f"index, keeping the submitted playing handicap {submitted}"
        )
        return submitted
    if computed != submitted:
        logger.warning(
            f"Match (id={match_db.id}): submitted playing handicap {submitted} for "
            f"'{golfers_db[0].name}' differs from computed {computed}; saving computed"
        )
    return computed
