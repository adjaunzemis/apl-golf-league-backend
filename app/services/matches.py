"""Match rules: scheduling single matches and posting match rounds."""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol

from loguru import logger
from sqlmodel import Session

from app.database import courses as db_courses
from app.database import flights as db_flights
from app.database import golfers as db_golfers
from app.database import matches as db_matches
from app.database import rounds as db_rounds
from app.database import teams as db_teams
from app.exceptions import ConflictError, NotFoundError, ValidationError
from app.models.golfer import Golfer, GolferTeamData
from app.models.hole import Hole
from app.models.hole_result import HoleResult, HoleResultValidationRequest
from app.models.match import (
    Match,
    MatchCreate,
    MatchData,
    MatchDataWithCount,
    MatchHoleWinner,
    MatchInput,
    MatchPreview,
    MatchPreviewInput,
    MatchPreviewRound,
    MatchScorecard,
    MatchUpdate,
    ScorecardGolfer,
    ScorecardTeam,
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
from app.models.team_golfer_link import TeamRole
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
    winner, winner_team_id = _winner(match, match.home_score, match.away_score)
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
    playing_handicap: int | None
    scored: RoundValidationResponse


class _Teams(Protocol):
    """The two teams playing: a match, or the input for a preview."""

    home_team_id: int
    away_team_id: int


def _winner(
    match: _Teams, home_score: float | None, away_score: float | None
) -> tuple[MatchHoleWinner | None, int | None]:
    """The team with more points (#435), or a tie; None until scored."""
    if home_score is None or away_score is None:
        return None, None
    if home_score > away_score:
        return MatchHoleWinner.HOME, match.home_team_id
    if away_score > home_score:
        return MatchHoleWinner.AWAY, match.away_team_id
    return MatchHoleWinner.TIE, None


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
    session: Session,
    teams: _Teams,
    date_played: datetime,
    rounds: list[RoundInput],
    *,
    match_id: int | None = None,
    log: bool = True,
) -> list[_ScoredRound]:
    """Looks up each round's records, computes its playing handicap and scores
    its holes. Writes nothing. Raises NotFoundError for a missing record and
    ValidationError for a team that isn't one of the two playing; invalid hole
    scores, and a missing playing handicap, are reported in each round, not
    raised. A round without a playing handicap is scored with no strokes."""
    scored_rounds = []
    for round_input in rounds:
        golfers_db = []
        for golfer_id in round_input.golfer_ids:
            golfer_db = db_golfers.get_by_id(session, golfer_id)
            if not golfer_db:
                raise NotFoundError(f"Golfer (id={golfer_id}) not found")
            golfers_db.append(golfer_db)

        team_db = db_teams.get_by_id(session, round_input.team_id)
        if not team_db:
            raise NotFoundError(f"Team (id={round_input.team_id}) not found")
        if team_db.id not in (teams.home_team_id, teams.away_team_id):
            raise ValidationError(
                f"Team (id={team_db.id}) is not playing in match (id={match_id})"
                if match_id is not None
                else f"Team (id={team_db.id}) is not one of the teams playing"
            )

        tee_db = db_courses.get_tee(session, round_input.tee_id)
        if not tee_db:
            raise NotFoundError(f"Tee (id={round_input.tee_id}) not found")
        playing_handicap = _playing_handicap(
            session,
            match_id,
            date_played,
            round_input,
            golfers_db,
            tee_db,
            log=log,
        )

        holes_db = []
        for hole_result_input in round_input.holes:
            hole_db = db_courses.get_hole(session, hole_result_input.hole_id)
            if not hole_db:
                raise NotFoundError(f"Hole (id={hole_result_input.hole_id}) not found")
            holes_db.append(hole_db)

        scored = scoring_service.validate_round(
            RoundValidationRequest(
                date_played=date_played,
                course_handicap=playing_handicap or 0,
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
    if any(r.playing_handicap_override is not None for r in match_input.rounds):
        raise ValidationError(
            "Playing handicaps can't be overridden for flight matches"
        )
    match_db = _get_match_for_input(session, match_input)
    flight_db = db_flights.get_by_id(session, match_db.flight_id)
    if flight_db.locked and not allow_locked_flight:
        raise ConflictError(f"Flight '{flight_db.name} ({flight_db.year})' is locked")
    if len(db_rounds.find_match_rounds(session, match_input.match_id)) > 0:
        raise ConflictError(
            f"Rounds already submitted for match (id={match_input.match_id})"
        )

    scored_rounds = _score_rounds(
        session,
        match_db,
        match_input.date_played,
        match_input.rounds,
        match_id=match_db.id,
    )
    for scored_round in scored_rounds:
        if scored_round.playing_handicap is None:
            names = " and ".join(g.name for g in scored_round.golfers_db)
            raise ValidationError(
                f"Cannot score the round for {names}: no handicap index and no "
                "playing handicap given"
            )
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
    match_id: int | None,
    date_played: datetime,
    round_input: RoundInput,
    golfers_db: list[Golfer],
    tee_db: Tee,
    *,
    log: bool = True,
) -> int | None:
    """The playing handicap for a round (#433): computed from the golfer's
    handicap index and the tee. The submitted one (which may be None) is kept
    only if it can't be computed: a round for more than one golfer, or no
    established index."""
    submitted = round_input.golfer_playing_handicap
    if len(golfers_db) != 1:
        return submitted
    holes = db_courses.get_holes_by_tee_id(session, tee_db.id)
    computed = handicaps_service.playing_handicap_on_tee(
        golfers_db[0], tee_db, holes, date_played
    )
    # Only a handicap the client actually sent is compared: the current
    # frontend sends none (#431)
    if computed is None:
        if not log or submitted is None:
            return submitted
        logger.warning(
            f"Match (id={match_id}): '{golfers_db[0].name}' has no handicap "
            f"index, keeping the submitted playing handicap {submitted}"
        )
        return submitted
    if log and submitted is not None and computed != submitted:
        logger.warning(
            f"Match (id={match_id}): submitted playing handicap {submitted} for "
            f"'{golfers_db[0].name}' differs from computed {computed}; saving computed"
        )
    return computed


def preview_match(
    session: Session, match_id: int, match_input: MatchInput
) -> MatchPreview:
    """What posting these rounds would give, without saving anything (#434).
    See _preview. Raises ValidationError if the path and body name different
    matches, and as post_rounds for missing records or a team not in the
    match. Doesn't check whether the flight is locked or rounds were already
    posted.
    """
    if match_input.match_id != match_id:
        raise ValidationError(
            f"Match input (match_id={match_input.match_id}) is not for match "
            f"(id={match_id})"
        )
    match_db = _get_match_for_input(session, match_input)
    scored_rounds = _score_rounds(
        session,
        match_db,
        match_input.date_played,
        match_input.rounds,
        match_id=match_db.id,
        log=False,
    )
    return _preview(match_db, match_input.date_played, scored_rounds, match_db.id)


def preview_rounds(session: Session, preview_input: MatchPreviewInput) -> MatchPreview:
    """A preview for two teams without a match: a printed blank scorecard,
    for example. Raises NotFoundError for a missing record and ValidationError
    for a round of another team, or two teams that are the same."""
    if preview_input.home_team_id == preview_input.away_team_id:
        raise ValidationError("The home and away teams must be different")
    for team_id in (preview_input.home_team_id, preview_input.away_team_id):
        if db_teams.get_by_id(session, team_id) is None:
            raise NotFoundError(f"Team (id={team_id}) not found")
    scored_rounds = _score_rounds(
        session,
        preview_input,
        preview_input.date_played,
        preview_input.rounds,
        log=False,
    )
    return _preview(preview_input, preview_input.date_played, scored_rounds, None)


def _preview(
    teams: _Teams,
    date_played: datetime,
    scored_rounds: list[_ScoredRound],
    match_id: int | None,
) -> MatchPreview:
    """The computed playing handicaps, each hole's strokes, net, maximum and
    validity, the hole results and, when every score is valid, the points and
    winner. A gross score of 0 is a hole not yet entered. A round without a
    playing handicap (no index) is shown with no strokes, and isn't valid."""
    home_rounds = [
        r.scored for r in scored_rounds if r.team_db.id == teams.home_team_id
    ]
    away_rounds = [
        r.scored for r in scored_rounds if r.team_db.id == teams.away_team_id
    ]
    hole_counts = {len(r.holes) for r in home_rounds + away_rounds}
    can_score = (
        bool(home_rounds)
        and bool(away_rounds)
        and len(hole_counts) == 1
        and 0 not in hole_counts
    )
    is_valid = can_score and all(
        r.scored.is_valid and r.playing_handicap is not None for r in scored_rounds
    )

    hole_results = []
    home_score = away_score = None
    if can_score:
        hole_results, home_score, away_score = scoring_service.compute_match_results(
            home_team_rounds=home_rounds,
            away_team_rounds=away_rounds,
            date_played=date_played,
        )
        if not is_valid:
            home_score = away_score = None

    winner, winner_team_id = _winner(teams, home_score, away_score)
    return MatchPreview(
        match_id=match_id,
        rounds=[
            MatchPreviewRound(
                team_id=r.team_db.id,
                golfer_ids=[g.id for g in r.golfers_db],
                tee_id=r.tee_db.id,
                playing_handicap=r.playing_handicap,
                holes=r.scored.holes,
                is_valid=r.scored.is_valid and r.playing_handicap is not None,
            )
            for r in scored_rounds
        ],
        hole_results=hole_results,
        is_valid=is_valid,
        home_score=home_score,
        away_score=away_score,
        winner=winner,
        winner_team_id=winner_team_id,
    )


def get_match_scorecard(
    session: Session, match_id: int, track_id: int, date_played: datetime
) -> MatchScorecard:
    """A blank scorecard for the match on a track (#434): each team's golfers
    (players first, then substitutes) with their division's tee on the track,
    playing handicap, and strokes and maximum strokes on each hole.

    The tee is the division's primary tee if it is on the track, otherwise its
    secondary tee; a golfer whose division has neither gets no tee or
    handicap. Raises NotFoundError for a missing match or track, and
    ValidationError for a track without holes.
    """
    match_db = db_matches.get_match(session, match_id)
    if match_db is None:
        raise NotFoundError("Match not found")
    tracks = db_courses.get_tracks_by_id(session, [track_id])
    if not tracks:
        raise NotFoundError(f"Track (id={track_id}) not found")
    track_tee_ids = {tee.id for tee in tracks[0].tees}
    if not track_tee_ids:
        raise ValidationError(f"Track (id={track_id}) has no tees")

    tee_by_division: dict[int, int] = {}
    for division in db_flights.get_divisions(session, match_db.flight_id):
        for tee_id in (division.primary_tee_id, division.secondary_tee_id):
            if tee_id in track_tee_ids:
                tee_by_division[division.id] = tee_id
                break

    tees: dict[int, tuple[Tee, list[Hole]]] = {}

    def scorecard_golfer(golfer: GolferTeamData) -> ScorecardGolfer:
        tee_id = tee_by_division.get(golfer.division_id)
        scorecard = ScorecardGolfer(
            golfer_id=golfer.golfer_id,
            golfer_name=golfer.golfer_name,
            role=golfer.golfer_role,
            division_id=golfer.division_id,
            division_name=golfer.division_name,
            tee_id=tee_id,
        )
        if tee_id is None:
            return scorecard
        if tee_id not in tees:
            tees[tee_id] = (
                db_courses.get_tee(session, tee_id),
                sorted(
                    db_courses.get_holes_by_tee_id(session, tee_id),
                    key=lambda h: h.number,
                ),
            )
        tee_db, holes = tees[tee_id]
        info = handicaps_service.golfer_playing_info(
            db_golfers.get_by_id(session, golfer.golfer_id),
            tee_db,
            holes,
            date_played,
        )
        return scorecard.model_copy(
            update={
                "handicap_index": info.handicap_index,
                "playing_handicap": info.playing_handicap,
                "holes": info.holes,
            }
        )

    def scorecard_team(team_id: int) -> ScorecardTeam:
        team_db = db_teams.get_by_id(session, team_id)
        golfers = sorted(
            db_teams.get_golfers(session, team_id),
            key=lambda g: (g.golfer_role == TeamRole.SUBSTITUTE, g.golfer_name),
        )
        return ScorecardTeam(
            team_id=team_db.id,
            team_name=team_db.name,
            golfers=[scorecard_golfer(g) for g in golfers],
        )

    return MatchScorecard(
        match_id=match_db.id,
        flight_id=match_db.flight_id,
        week=match_db.week,
        track_id=track_id,
        date_played=date_played,
        home_team=scorecard_team(match_db.home_team_id),
        away_team=scorecard_team(match_db.away_team_id),
    )
