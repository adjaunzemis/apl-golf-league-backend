"""Tournament rules: saving tournaments, posting rounds, and handicaps."""

import math
from dataclasses import dataclass
from datetime import datetime, timezone

from loguru import logger
from sqlmodel import Session

from app.database import courses as db_courses
from app.database import golfers as db_golfers
from app.database import rounds as db_rounds
from app.database import teams as db_teams
from app.database import tournaments as db_tournaments
from app.exceptions import (
    ConflictError,
    NotFoundError,
    ValidationError,
)
from app.models.composite import TournamentData
from app.models.division import TournamentDivision
from app.models.golfer import Golfer, GolferTeamData, TeamGolferStatistics
from app.models.hole import Hole
from app.models.hole_result import HoleResult, HoleResultValidationRequest
from app.models.round import (
    Round,
    RoundInput,
    RoundResults,
    RoundSummary,
    RoundType,
    RoundValidationRequest,
    RoundValidationResponse,
    ScoringType,
)
from app.models.team import Team
from app.models.tee import Tee
from app.models.tournament import (
    Tournament,
    TournamentCreate,
    TournamentGolferHandicapData,
    TournamentInput,
    TournamentPreview,
    TournamentPreviewRound,
    TournamentScorecardRound,
    TournamentStandings,
    TournamentStandingsGolfer,
    TournamentStandingsTeam,
    TournamentStatistics,
    TournamentTeamHandicapData,
    TournamentTeamRound,
    TournamentTeamScorecard,
)
from app.services import divisions as divisions_service
from app.services import handicaps as handicaps_service
from app.services import rounds as rounds_service
from app.services import scoring as scoring_service
from app.utilities import tournament_scoring
from app.utilities.golfer_statistics import add_round
from app.utilities.handicap_systems import get_handicap_system_for_year


def get_tournament_data(session: Session, tournament_id: int) -> TournamentData:
    """The tournament with its divisions, and its teams with their rounds.

    Raises NotFoundError if the tournament doesn't exist.
    """
    tournaments = db_tournaments.get_tournaments(
        session=session, tournament_ids=(tournament_id,)
    )
    if not tournaments:
        raise NotFoundError("Tournament not found")
    tournament_data = tournaments[0]
    tournament_data.divisions = db_tournaments.get_divisions_in_tournaments(
        session=session, tournament_ids=(tournament_id,)
    )
    tournament_data.teams = db_tournaments.get_teams_in_tournaments(
        session=session, tournament_ids=(tournament_id,)
    )
    round_data = db_rounds.get_rounds_for_tournament(
        session=session, tournament_id=tournament_id
    )
    for team in tournament_data.teams:
        team.rounds = [round for round in round_data if round.team_id == team.id]
    return tournament_data


def create_tournament(
    session: Session, tournament_data: TournamentCreate
) -> Tournament:
    """Saves a new tournament with its divisions.

    Raises ValidationError if the tournament or a division has an id: creating
    never changes an existing record (#407).
    """
    if tournament_data.id is not None:
        raise ValidationError("A new tournament can't have an id")
    if any(division.id is not None for division in tournament_data.divisions or []):
        raise ValidationError("A new tournament's divisions can't have ids")
    # TODO: Validate tournament data (e.g. division tees against tournament course tees)
    return _save_tournament(session, tournament_data)


def update_tournament(
    session: Session, tournament_id: int, tournament_data: TournamentCreate
) -> Tournament:
    """Saves changes to a tournament and its divisions.

    Raises NotFoundError if the tournament, or a division referenced by id,
    doesn't exist, and ValidationError if the data names another tournament or
    another tournament's or flight's division; nothing is saved then.
    """
    tournament_db = db_tournaments.get_by_id(session, tournament_id)
    if tournament_db is None:
        raise NotFoundError("Tournament not found")
    if tournament_data.id not in (None, tournament_id):
        raise ValidationError("Tournament id doesn't match the URL")
    divisions_service.check_ids_belong_to(
        session,
        tournament_data.divisions or [],
        {division.id for division in tournament_db.divisions},
        owner="tournament",
    )
    # TODO: Validate tournament data (e.g. division tees against tournament course tees)
    return _save_tournament(
        session, tournament_data.model_copy(update={"id": tournament_id})
    )


def delete_tournament(session: Session, tournament_id: int) -> None:
    """Raises NotFoundError if the tournament doesn't exist."""
    if db_tournaments.delete_tournament(session, tournament_id) is None:
        raise NotFoundError("Tournament not found")
    session.commit()


def _save_tournament(session: Session, tournament_data: TournamentCreate) -> Tournament:
    """Commits once: if a division is missing, the upsert raises NotFoundError
    before the commit and nothing is saved."""
    tournament_db = db_tournaments.upsert_tournament(session, tournament_data)
    session.commit()
    session.refresh(tournament_db)
    return tournament_db


@dataclass(frozen=True)
class _ScoredRound:
    """A submitted tournament round, its records and how it scores, before
    anything is written."""

    round_input: RoundInput
    golfers_db: list[Golfer]
    team_db: Team
    tee_db: Tee
    holes_db: list[Hole]  # in the order submitted
    playing_handicap: int
    scored: RoundValidationResponse


def _round_records(
    session: Session, round_input: RoundInput
) -> tuple[list[Golfer], Team, Tee]:
    """The round's golfers, team and tee, after checking its golfer list."""
    if not round_input.golfer_ids:
        raise ValidationError(
            f"Round for team (id={round_input.team_id}) has no golfers"
        )
    if len(round_input.golfer_ids) > MAX_ROUND_GOLFERS:
        raise ValidationError(
            f"Round for team (id={round_input.team_id}) has "
            f"{len(round_input.golfer_ids)} golfers; at most {MAX_ROUND_GOLFERS}"
        )
    if len(set(round_input.golfer_ids)) != len(round_input.golfer_ids):
        raise ValidationError(
            f"Round for team (id={round_input.team_id}) lists a golfer more than once"
        )
    golfers_db = []
    for golfer_id in round_input.golfer_ids:
        golfer_db = db_golfers.get_by_id(session, golfer_id)
        if not golfer_db:
            raise NotFoundError(f"Golfer (id={golfer_id}) not found")
        golfers_db.append(golfer_db)
    team_db = db_teams.get_by_id(session, round_input.team_id)
    if not team_db:
        raise NotFoundError(f"Team (id={round_input.team_id}) not found")
    tee_db = db_courses.get_tee(session, round_input.tee_id)
    if not tee_db:
        raise NotFoundError(f"Tee (id={round_input.tee_id}) not found")
    return golfers_db, team_db, tee_db


def _score_round(
    session: Session,
    tournament_db: Tournament,
    round_input: RoundInput,
    records: tuple[list[Golfer], Team, Tee],
    date_played: datetime,
    *,
    log: bool = True,
) -> _ScoredRound:
    """Computes the round's playing handicap (or takes its override) and
    scores its holes. Writes nothing; invalid scores are reported in
    `scored`, not raised."""
    golfers_db, team_db, tee_db = records
    playing_handicap = tournament_playing_handicap(
        tournament_db,
        golfers_db,
        tee_db,
        db_courses.get_holes_by_tee_id(session, tee_db.id),
        date_played,
    )
    submitted = round_input.golfer_playing_handicap
    if round_input.playing_handicap_override is not None:
        if log:
            logger.info(
                f"Tournament (id={tournament_db.id}): playing handicap for "
                f"{_names(golfers_db)} set to {round_input.playing_handicap_override} "
                f"(computed {playing_handicap})"
            )
        playing_handicap = round_input.playing_handicap_override
    elif log and submitted is not None and submitted != playing_handicap:
        logger.warning(
            f"Tournament (id={tournament_db.id}): submitted playing handicap "
            f"{submitted} for {_names(golfers_db)} differs from computed "
            f"{playing_handicap}; saving computed"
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
    return _ScoredRound(
        round_input=round_input,
        golfers_db=golfers_db,
        team_db=team_db,
        tee_db=tee_db,
        holes_db=holes_db,
        playing_handicap=playing_handicap,
        scored=scored,
    )


def _get_open_tournament(session: Session, tournament_id: int) -> Tournament:
    tournament_db = db_tournaments.get_by_id(session, tournament_id)
    if not tournament_db:
        raise NotFoundError(f"Tournament (id={tournament_id}) not found")
    return tournament_db


def post_rounds(
    session: Session, tournament_input: TournamentInput
) -> list[RoundSummary]:
    """Saves the tournament's new rounds with their hole results.

    A golfer plays in one round (group) per tee in a tournament. A round whose
    golfers already have exactly that round on the tee is skipped, so posting
    again changes nothing; one that puts a golfer in a second round on the tee
    raises ConflictError. All rounds are committed together, so an error leaves
    nothing behind. Playing handicaps are computed on the server (#431, D4):
    a submitted one that differs is logged and ignored, but a round's
    playing_handicap_override (set by hand by the tournament scorer) is used.
    Raises NotFoundError for a missing record, ValidationError for a round
    without golfers, listing one twice or with more than 4, or with a hole
    score outside 1 to the maximum strokes (D5), and ConflictError if the
    tournament is locked.
    """
    ahs = get_handicap_system_for_year(tournament_input.date_played.year)
    tournament_db = _get_open_tournament(session, tournament_input.tournament_id)
    if tournament_db.locked:
        raise ConflictError(
            f"Tournament '{tournament_db.name} ({tournament_db.year})' is locked"
        )

    round_ids = []
    for round_input in tournament_input.rounds:
        records = _round_records(session, round_input)
        golfers_db, _, tee_db = records
        if _round_already_posted(session, tournament_db, tee_db.id, golfers_db):
            continue
        scored_round = _score_round(
            session, tournament_db, round_input, records, tournament_input.date_played
        )
        if not scored_round.scored.is_valid:
            holes = ", ".join(
                f"hole {h.number} ({h.gross_score}, allowed 1-{h.max_gross_score})"
                for h in scored_round.scored.holes
                if not h.is_valid
            )
            raise ValidationError(f"Invalid scores for {_names(golfers_db)}: {holes}")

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
                playing_handicap=scored_round.playing_handicap,
            )

        for hole_db, hole_result_input in zip(
            scored_round.holes_db, round_input.holes, strict=True
        ):
            score = rounds_service.score_hole(
                ahs,
                par=hole_db.par,
                stroke_index=hole_db.stroke_index,
                gross_score=hole_result_input.gross_score,
                playing_handicap=scored_round.playing_handicap,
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

    session.commit()
    # TODO: clean up implementation of response
    return db_rounds.get_round_summaries(session=session, round_ids=round_ids)


def preview_rounds(
    session: Session, tournament_id: int, tournament_input: TournamentInput
) -> TournamentPreview:
    """What posting these rounds would give, without saving anything (#436):
    each round's playing handicap, each hole's strokes, net, maximum and
    validity, and each team's round on each track under the tournament's
    format. A gross score of 0 is a hole not yet entered. Raises
    ValidationError if the path and body name different tournaments, and as
    post_rounds for missing records or a bad golfer list. Doesn't check
    whether the tournament is locked or the rounds were already posted."""
    if tournament_input.tournament_id != tournament_id:
        raise ValidationError(
            f"Tournament input (tournament_id={tournament_input.tournament_id}) "
            f"is not for tournament (id={tournament_id})"
        )
    tournament_db = _get_open_tournament(session, tournament_id)
    scored_rounds = [
        _score_round(
            session,
            tournament_db,
            round_input,
            _round_records(session, round_input),
            tournament_input.date_played,
            log=False,
        )
        for round_input in tournament_input.rounds
    ]

    num_balls, par_multiplier = _team_format(tournament_db)
    groups: dict[tuple[int, int], list[RoundValidationResponse]] = {}
    for r in scored_rounds:
        groups.setdefault((r.team_db.id, r.tee_db.track_id), []).append(r.scored)
    return TournamentPreview(
        tournament_id=tournament_db.id,
        rounds=[
            TournamentPreviewRound(
                team_id=r.team_db.id,
                golfer_ids=[g.id for g in r.golfers_db],
                track_id=r.tee_db.track_id,
                tee_id=r.tee_db.id,
                playing_handicap=r.playing_handicap,
                holes=r.scored.holes,
                is_valid=r.scored.is_valid,
            )
            for r in scored_rounds
        ],
        team_rounds=[
            tournament_scoring.team_round(
                team_id, track_id, rounds, num_balls, par_multiplier
            )
            for (team_id, track_id), rounds in groups.items()
        ],
        is_valid=all(r.scored.is_valid for r in scored_rounds),
    )


def _team_format(tournament: Tournament) -> tuple[int | None, int]:
    """How many scores count on a hole (None: all of them) and the par
    multiplier: best-N counts N and plays to N x par, a scramble counts its
    one score, otherwise every score counts."""
    if tournament.scramble:
        return 1, 1
    if tournament.bestball:
        return tournament.bestball, tournament.bestball
    return None, 1


def get_team_rounds(
    session: Session, tournament_id: int, team_id: int
) -> list[TournamentTeamRound]:
    """The team's round on each track from its posted rounds, under the
    tournament's format (as in the preview). Raises NotFoundError for a
    missing tournament or a team that isn't in it."""
    tournament_db = _get_open_tournament(session, tournament_id)
    _get_tournament_team(session, tournament_id, team_id)
    num_balls, par_multiplier = _team_format(tournament_db)
    groups: dict[int, dict[int, RoundResults]] = {}
    for round_results in db_tournaments.get_rounds_for_team(session, team_id):
        # A scramble round is listed once for each of its golfers
        groups.setdefault(round_results.track_id, {})[round_results.round_id] = (
            round_results
        )
    return [
        tournament_scoring.team_round(
            team_id, track_id, list(rounds.values()), num_balls, par_multiplier
        )
        for track_id, rounds in groups.items()
    ]


def _get_tournament_team(session: Session, tournament_id: int, team_id: int) -> Team:
    team_db = db_teams.get_by_id(session, team_id)
    if (
        team_db is None
        or db_teams.get_tournament_id_for_team(session, team_id) != tournament_id
    ):
        raise NotFoundError(
            f"Team (id={team_id}) not found in tournament (id={tournament_id})"
        )
    return team_db


def get_team_scorecard(
    session: Session, tournament_id: int, team_id: int
) -> TournamentTeamScorecard:
    """A blank scorecard for a tournament team (#436): a round on each of its
    division's tees (primary, then secondary) for each golfer, or for the
    whole team in a scramble, with the playing handicap computed as for
    posting (D4) and each hole's strokes and maximum.

    Tees come from each golfer's division by id. A golfer whose division
    isn't one of the tournament's gets no rounds. Raises NotFoundError for a
    missing tournament or a team that isn't in it.
    """
    tournament_db = _get_open_tournament(session, tournament_id)
    team_db = _get_tournament_team(session, tournament_id, team_id)
    date_played = tournament_db.date or datetime.now(timezone.utc)
    divisions = {d.id: d for d in db_tournaments.get_divisions(session, tournament_id)}
    golfers = [
        g for g in db_teams.get_golfers(session, team_id) if g.division_id in divisions
    ]
    for golfer in db_teams.get_golfers(session, team_id):
        if golfer.division_id not in divisions:
            logger.warning(
                f"Tournament (id={tournament_id}): '{golfer.golfer_name}' is in "
                f"division '{golfer.division_name}', not one of the tournament's"
            )

    def division_tees(division_id: int) -> list[int]:
        division = divisions[division_id]
        tee_ids = [division.primary_tee_id]
        if division.secondary_tee_id and division.secondary_tee_id not in tee_ids:
            tee_ids.append(division.secondary_tee_id)
        return tee_ids

    def scorecard_round(
        golfers: list[GolferTeamData], division_id: int, tee_id: int
    ) -> TournamentScorecardRound:
        tee_db = db_courses.get_tee(session, tee_id)
        holes = sorted(
            db_courses.get_holes_by_tee_id(session, tee_id), key=lambda h: h.number
        )
        golfers_db = [db_golfers.get_by_id(session, g.golfer_id) for g in golfers]
        playing_handicap = tournament_playing_handicap(
            tournament_db, golfers_db, tee_db, holes, date_played
        )
        return TournamentScorecardRound(
            golfer_ids=[g.golfer_id for g in golfers],
            golfer_names=[g.golfer_name for g in golfers],
            division_id=division_id,
            course_id=tournament_db.course_id,
            track_id=tee_db.track_id,
            tee_id=tee_db.id,
            playing_handicap=playing_handicap,
            holes=handicaps_service.hole_playing_info(
                holes, playing_handicap, date_played
            ),
        )

    rounds: list[TournamentScorecardRound] = []
    if tournament_db.scramble and golfers:
        # One round per tee for the whole team, on the first golfer's tees
        division_id = golfers[0].division_id
        if len(golfers) > MAX_ROUND_GOLFERS:
            raise ValidationError(
                f"Team '{team_db.name}' has {len(golfers)} golfers; a scramble "
                f"round has at most {MAX_ROUND_GOLFERS}"
            )
        rounds = [
            scorecard_round(golfers, division_id, tee_id)
            for tee_id in division_tees(division_id)
        ]
    else:
        rounds = [
            scorecard_round([golfer], golfer.division_id, tee_id)
            for golfer in golfers
            for tee_id in division_tees(golfer.division_id)
        ]
    return TournamentTeamScorecard(
        tournament_id=tournament_db.id,
        team_id=team_db.id,
        team_name=team_db.name,
        date_played=date_played,
        rounds=rounds,
    )


# --- Handicaps -------------------------------------------------------------------


def compute_team_handicap_scramble(handicaps: list[int]) -> int:
    """Computes team handicap for a scramble event using USGA-recommended weighting."""
    if len(handicaps) < 2 or len(handicaps) > 4:
        err_msg = f"Cannot compute tournament team handicap for team with {len(handicaps)} players"
        logger.error(err_msg)
        raise ValueError(err_msg)

    sorted_handicaps = sorted(handicaps)
    if len(sorted_handicaps) == 2:
        hcp_a, hcp_b, hcp_c, hcp_d = [
            sorted_handicaps[0],
            sorted_handicaps[0],
            sorted_handicaps[1],
            sorted_handicaps[1],
        ]
    elif len(sorted_handicaps) == 3:
        hcp_a, hcp_b, hcp_c, hcp_d = [
            sorted_handicaps[0],
            sorted_handicaps[1],
            sorted_handicaps[1],
            sorted_handicaps[2],
        ]
    else:
        hcp_a, hcp_b, hcp_c, hcp_d = [
            sorted_handicaps[0],
            sorted_handicaps[1],
            sorted_handicaps[2],
            sorted_handicaps[3],
        ]

    # Half up, like every playing handicap (#431, D2)
    return math.floor(0.25 * hcp_a + 0.20 * hcp_b + 0.15 * hcp_c + 0.10 * hcp_d + 0.5)


MAX_ROUND_GOLFERS = 4


def tournament_playing_handicap(
    tournament: Tournament,
    golfers: list[Golfer],
    tee: Tee,
    holes: list[Hole],
    date_played: datetime,
) -> int:
    """The playing handicap for a tournament round on one tee (#431, D4).

    Each golfer plays to round_half_up(allowance x course handicap on the
    tee), with the allowance for the format (0.7 in a shamble). A golfer
    without an index plays as scratch (0). A round for a group (a scramble)
    uses the USGA weighting of its golfers' handicaps.
    """
    allowance = get_handicap_system_for_year(date_played.year).get_handicap_allowance(
        is_shamble=bool(tournament.shamble)
    )
    handicaps = [
        handicaps_service.playing_handicap_on_tee(
            golfer, tee, holes, date_played, allowance=allowance
        )
        or 0
        for golfer in golfers
    ]
    if len(handicaps) == 1:
        return handicaps[0]
    return compute_team_handicap_scramble(handicaps)


def _names(golfers: list[Golfer]) -> str:
    return " and ".join(golfer.name for golfer in golfers)


def _round_already_posted(
    session: Session, tournament_db: Tournament, tee_id: int, golfers_db: list[Golfer]
) -> bool:
    """Whether a round on the tee with exactly these golfers already exists.

    Raises ConflictError if any of them is in a different round on the tee.
    """
    golfer_ids = {golfer_db.id for golfer_db in golfers_db}
    golfers_by_round: dict[int, set[int]] = {}
    for link in db_rounds.get_tournament_round_golfer_links(
        session, tournament_db.id, tee_id, list(golfer_ids)
    ):
        golfers_by_round.setdefault(link.round_id, set()).add(link.golfer_id)
    if not golfers_by_round:
        return False
    if golfer_ids in golfers_by_round.values():
        return True

    golfer_db = next(
        golfer_db
        for golfer_db in golfers_db
        if any(golfer_db.id in golfers for golfers in golfers_by_round.values())
    )
    raise ConflictError(
        f"Golfer '{golfer_db.name}' already has a different round on this tee in "
        f"tournament '{tournament_db.name} ({tournament_db.year})'"
    )


def compile_tournament_handicaps(
    *, session: Session, tournament_id: int
) -> tuple[list[TournamentGolferHandicapData], list[TournamentTeamHandicapData]]:
    tournament = db_tournaments.get_by_id(session, tournament_id)
    if tournament is None:
        err_msg = f"Cannot find tournament with id {tournament_id}"
        logger.error(err_msg)
        raise NotFoundError(err_msg)
    logger.info(
        f"Compiling tournament handicap data for '{tournament.name}' ({tournament.year})"
    )

    ahs = get_handicap_system_for_year(tournament.year)
    logger.info(f"Using handicap system: {type(ahs)}")

    handicap_allowance = ahs.get_handicap_allowance(
        is_shamble=(not (tournament.shamble is None) and tournament.shamble)
    )
    logger.info(f"Handicap allowance: {handicap_allowance}")

    course = db_courses.get_courses_by_id(
        session=session, course_ids=[tournament.course_id]
    )
    if len(course) != 1:
        err_msg = f"Cannot find tournament course by id {tournament.course_id}"
        logger.error(err_msg)
        raise ValueError(err_msg)
    course = course[0]
    logger.info(f"Tournament course: '{course.name}' ({course.year})")

    divisions = db_tournaments.get_divisions(
        session=session, tournament_id=tournament_id
    )
    logger.info(f"Tournament divisions: {[div.name for div in divisions]}")
    divisions_by_id = {div.id: div for div in divisions}

    teams = db_tournaments.get_teams(session=session, tournament_id=tournament_id)
    if teams is None:
        err_msg = f"Cannot find teams for tournament {tournament.name}"
        logger.error(err_msg)
        raise ValueError(err_msg)
    logger.info(f"Processing handicaps for {len(teams)} teams")

    if tournament.date is None:
        err_msg = "Cannot compute handicaps for tournament without date"
        logger.error(err_msg)
        raise ValueError(err_msg)

    tees: dict[int, tuple[Tee, list[Hole]]] = {}

    def tee_and_holes(tee_id: int) -> tuple[Tee, list[Hole]]:
        if tee_id not in tees:
            tees[tee_id] = (
                db_courses.get_tee(session, tee_id),
                db_courses.get_holes_by_tee_id(session, tee_id),
            )
        return tees[tee_id]

    def handicap_on(golfers: list[Golfer], tee_id: int) -> int:
        tee, holes = tee_and_holes(tee_id)
        return tournament_playing_handicap(
            tournament, golfers, tee, holes, tournament.date
        )

    all_golfer_handicaps: list[TournamentGolferHandicapData] = []
    team_handicaps: list[TournamentTeamHandicapData] = []
    for team in teams:
        logger.info(f"Team '{team.name}', {len(team.golfers)} golfers")
        division_ids = {
            g.golfer_id: g.division_id
            for g in db_teams.get_golfers(session, team.team_id)
        }
        team_golfers: list[tuple[Golfer, TournamentDivision]] = []
        for golfer in team.golfers:
            golfer_division = divisions_by_id.get(division_ids.get(golfer.golfer_id))
            if golfer_division is None:
                logger.warning(
                    f"{team.name}: {golfer.name} is in division '{golfer.division}', "
                    "not one of the tournament's"
                )
                continue
            golfer_db = db_golfers.get_by_id(session, golfer.golfer_id)
            team_golfers.append((golfer_db, golfer_division))

            # D4: per-tee playing handicaps with the allowance, as on the rounds
            ph_front = handicap_on([golfer_db], golfer_division.primary_tee_id)
            ph_back = handicap_on([golfer_db], golfer_division.secondary_tee_id)
            data = TournamentGolferHandicapData(
                team=team.name,
                golfer=golfer.name,
                handicap_index=handicaps_service.handicap_index_for_round(
                    golfer_db, tournament.date
                ),
                division=golfer_division.name,
                front_tee=golfer_division.primary_tee_name,
                front_par=golfer_division.primary_tee_par,
                front_rating=golfer_division.primary_tee_rating,
                front_slope=golfer_division.primary_tee_slope,
                front_course_handicap=ph_front,
                back_tee=golfer_division.secondary_tee_name,
                back_par=golfer_division.secondary_tee_par,
                back_rating=golfer_division.secondary_tee_rating,
                back_slope=golfer_division.secondary_tee_slope,
                back_course_handicap=ph_back,
                tournament_course_handicap=ph_front + ph_back,
            )
            logger.info(
                f"{data.team}: {data.golfer} ({data.handicap_index}). Division: {data.division}, "
                f"Front: {data.front_tee} ({data.front_rating}/{data.front_slope}) -> {ph_front}, "
                f"Back: {data.back_tee} ({data.back_rating}/{data.back_slope}) -> {ph_back} | "
                f"Course Handicap = {data.tournament_course_handicap}"
            )
            all_golfer_handicaps.append(data)

        if tournament.scramble and team_golfers:
            # The team's scramble rounds, on the first golfer's tees, as on the
            # scorecard
            golfers_db = [g for g, _ in team_golfers]
            division = team_golfers[0][1]
            if not 2 <= len(golfers_db) <= MAX_ROUND_GOLFERS:
                logger.warning(
                    f"{team.name}: no scramble handicap for {len(golfers_db)} golfers"
                )
                continue
            front = handicap_on(golfers_db, division.primary_tee_id)
            back = handicap_on(golfers_db, division.secondary_tee_id)
            team_hcp = TournamentTeamHandicapData(
                team=team.name, tournament_team_handicap=front + back
            )
            logger.info(
                f"{team.name}: front {front}, back {back} -> "
                f"{team_hcp.tournament_team_handicap}"
            )
            team_handicaps.append(team_hcp)

    return (all_golfer_handicaps, team_handicaps)


def get_statistics(session: Session, tournament_id: int) -> TournamentStatistics:
    """Per-golfer scoring over the tournament's rounds, sorted by average gross
    score."""
    golfer_stats: dict[int, TeamGolferStatistics] = {}
    for rnd in db_rounds.get_rounds_for_tournament(session, tournament_id):
        if rnd.golfer_id not in golfer_stats:
            golfer_stats[rnd.golfer_id] = TeamGolferStatistics(
                golfer_id=rnd.golfer_id,
                golfer_name=rnd.golfer_name,
                golfer_team_id=rnd.team_id,
                golfer_team_role=rnd.role,
            )
        add_round(golfer_stats[rnd.golfer_id], rnd.holes)

    golfers = sorted(golfer_stats.values(), key=lambda g: g.gross_scoring.avg_score)
    return TournamentStatistics(tournament_id=tournament_id, golfers=golfers)


def get_standings(session: Session, tournament_id: int) -> TournamentStandings:
    """Team totals under the tournament's format (scramble or best-N), and
    individual totals if it has an individual competition. Not yet sorted."""
    tournament_info = db_tournaments.get_info(session, tournament_id)
    round_data = db_tournaments.get_round_results(session, tournament_id)
    standings = TournamentStandings(tournament_id=tournament_id)

    for team in db_tournaments.get_teams(session, tournament_id):
        team_rounds = [r for r in round_data if r.team_id == team.team_id]
        if tournament_info.scramble:
            gross_score, net_score = tournament_scoring.best_ball_scores(team_rounds)
        elif tournament_info.bestball > 0:
            gross_score, net_score = tournament_scoring.best_ball_scores(
                team_rounds, num_balls=tournament_info.bestball
            )
        else:
            continue
        standings.teams.append(
            TournamentStandingsTeam(
                team_id=team.team_id,
                team_name=team.name,
                gross_score=gross_score,
                net_score=net_score,
            )
        )
    # TODO: Sort team standings and determine positions

    if tournament_info.individual:
        for golfer_id in sorted({r.golfer_id for r in round_data}):
            golfer_rounds = [r for r in round_data if r.golfer_id == golfer_id]
            gross_score, net_score = tournament_scoring.individual_scores(golfer_rounds)
            standings.golfers.append(
                TournamentStandingsGolfer(
                    golfer_id=golfer_rounds[0].golfer_id,
                    golfer_name=golfer_rounds[0].golfer_name,
                    golfer_playing_handicap=sum(
                        r.golfer_playing_handicap
                        for r in golfer_rounds
                        if r.golfer_playing_handicap is not None
                    ),
                    gross_score=gross_score,
                    net_score=net_score,
                )
            )
    # TODO: Sort individual standings and determine positions

    return standings
