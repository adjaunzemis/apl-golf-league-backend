import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from rapidfuzz import fuzz
from sqlmodel import Session, select

from app.models.composite import GolferData, GolferTeamData
from app.models.division import Division
from app.models.flight import Flight
from app.models.flight_division_link import FlightDivisionLink
from app.models.golfer import Golfer, GolferCreate, GolferStatistics, GolferUpdate
from app.models.hole import Hole
from app.models.hole_result import HoleResult
from app.models.round import Round, ScoringType
from app.models.round_golfer_link import RoundGolferLink
from app.models.team import Team
from app.models.team_golfer_link import TeamGolferLink
from app.models.tournament import Tournament
from app.models.tournament_division_link import TournamentDivisionLink


@dataclass
class NameMatch:
    id: int
    name: str
    score: float


@dataclass
class NameCheckResult:
    is_unique: bool
    exact_matches: list[NameMatch]
    possible_matches: list[NameMatch]


def normalize_name(name: str) -> str:
    """Trim, collapse whitespace, lowercase."""
    return re.sub(r"\s+", " ", name.strip()).lower()


def find_exact_matches(
    session: Session, normalized_name: str, exclude_golfer_id: int | None = None
) -> list[Golfer]:
    """
    Finds exact matches using Python-side normalization for consistency.
    For large datasets, this could be pushed into SQL instead.
    """
    golfers = session.exec(select(Golfer)).all()
    if exclude_golfer_id is not None:
        golfers = [g for g in golfers if g.id != exclude_golfer_id]

    return [g for g in golfers if normalize_name(g.name) == normalized_name]


def score_name(a: str, b: str) -> float:
    """
    Returns similarity score in [0, 1].
    token_sort_ratio handles word order differences well.
    """
    return fuzz.token_sort_ratio(a, b) / 100.0


def find_fuzzy_matches(
    input_name: str, candidates: list[Golfer], threshold: float = 0.7, limit: int = 5
) -> list[NameMatch]:
    norm_input = normalize_name(input_name)

    results: list[NameMatch] = []

    for g in candidates:
        norm_candidate = normalize_name(g.name)
        score = score_name(norm_input, norm_candidate)

        if score >= threshold:
            results.append(NameMatch(id=g.id, name=g.name, score=score))

    return sorted(results, key=lambda x: x.score, reverse=True)[:limit]


def check_golfer_name_uniqueness(
    session: Session,
    name: str,
    fuzzy_threshold: float = 0.7,
    hard_block_threshold: float = 0.85,
    exclude_golfer_id: int | None = None,
) -> NameCheckResult:
    """
    Checks whether a golfer name is unique.

    Behavior:
    - Exact normalized match → NOT unique (hard fail)
    - High fuzzy match (>= hard_block_threshold) → NOT unique
    - Medium fuzzy match → allowed but flagged
    """

    normalized = normalize_name(name)

    # 1. Exact match check
    exact = find_exact_matches(session, normalized, exclude_golfer_id=exclude_golfer_id)
    exact_matches = [NameMatch(id=g.id, name=g.name, score=1.0) for g in exact]

    if exact_matches:
        return NameCheckResult(
            is_unique=False, exact_matches=exact_matches, possible_matches=[]
        )

    # 2. Fuzzy match check
    candidates = list(session.exec(select(Golfer)).all())
    if exclude_golfer_id is not None:
        candidates = [g for g in candidates if g.id != exclude_golfer_id]

    fuzzy_matches = find_fuzzy_matches(name, candidates, threshold=fuzzy_threshold)

    # 3. Decision logic
    is_unique = True

    if fuzzy_matches:
        top_score = fuzzy_matches[0].score
        if top_score >= hard_block_threshold:
            is_unique = False

    return NameCheckResult(
        is_unique=is_unique, exact_matches=[], possible_matches=fuzzy_matches
    )


def get_statistics(
    session: Session, golfer_id: int, year: int | None = None
) -> GolferStatistics | None:
    golfer_db = session.get(Golfer, golfer_id)
    if golfer_db is None:
        return None

    rounds_db = session.exec(
        select(Round)
        .join(RoundGolferLink, onclause=RoundGolferLink.round_id == Round.id)
        .where(RoundGolferLink.golfer_id == golfer_id)
        .where(Round.scoring_type == ScoringType.INDIVIDUAL)
    ).all()
    if year is not None:
        rounds_db = [
            round_db for round_db in rounds_db if round_db.date_played.year == year
        ]

    golfer_stats = GolferStatistics(
        golfer_id=golfer_db.id,
        golfer_name=golfer_db.name,
    )
    for round_db in rounds_db:
        golfer_stats.num_rounds += 1  # TODO: track repeat rounds

        par = 0
        gross_score = 0
        net_score = 0

        round_data = session.exec(
            select(HoleResult, Hole)
            .join(Hole, onclause=Hole.id == HoleResult.hole_id)
            .where(HoleResult.round_id == round_db.id)
        ).all()
        for hole_result, hole in round_data:
            golfer_stats.num_holes += 1

            par += hole.par

            # Gross scoring (hole)
            gross_score += hole_result.gross_score

            if hole_result.gross_score <= 1:
                golfer_stats.gross_scoring.num_aces += 1
            elif hole_result.gross_score == (hole.par - 3):
                golfer_stats.gross_scoring.num_albatrosses += 1
            elif hole_result.gross_score == (hole.par - 2):
                golfer_stats.gross_scoring.num_eagles += 1
            elif hole_result.gross_score == (hole.par - 1):
                golfer_stats.gross_scoring.num_birdies += 1
            elif hole_result.gross_score == hole.par:
                golfer_stats.gross_scoring.num_pars += 1
            elif hole_result.gross_score == (hole.par + 1):
                golfer_stats.gross_scoring.num_bogeys += 1
            elif hole_result.gross_score == (hole.par + 2):
                golfer_stats.gross_scoring.num_double_bogeys += 1
            elif hole_result.gross_score > (hole.par + 2):
                golfer_stats.gross_scoring.num_others += 1

            # Gross scoring (hole)
            net_score += hole_result.net_score

            if hole_result.net_score <= 1:
                golfer_stats.net_scoring.num_aces += 1
            elif hole_result.net_score == (hole.par - 3):
                golfer_stats.net_scoring.num_albatrosses += 1
            elif hole_result.net_score == (hole.par - 2):
                golfer_stats.net_scoring.num_eagles += 1
            elif hole_result.net_score == (hole.par - 1):
                golfer_stats.net_scoring.num_birdies += 1
            elif hole_result.net_score == hole.par:
                golfer_stats.net_scoring.num_pars += 1
            elif hole_result.net_score == (hole.par + 1):
                golfer_stats.net_scoring.num_bogeys += 1
            elif hole_result.net_score == (hole.par + 2):
                golfer_stats.net_scoring.num_double_bogeys += 1
            elif hole_result.net_score > (hole.par + 2):
                golfer_stats.net_scoring.num_others += 1

            # Scoring by hole type
            if hole.par == 3:
                golfer_stats.num_par_3_holes += 1
                golfer_stats.gross_scoring.avg_par_3_score += (
                    hole_result.gross_score - golfer_stats.gross_scoring.avg_par_3_score
                ) / golfer_stats.num_par_3_holes
                golfer_stats.net_scoring.avg_par_3_score += (
                    hole_result.net_score - golfer_stats.net_scoring.avg_par_3_score
                ) / golfer_stats.num_par_3_holes
            elif hole.par == 4:
                golfer_stats.num_par_4_holes += 1
                golfer_stats.gross_scoring.avg_par_4_score += (
                    hole_result.gross_score - golfer_stats.gross_scoring.avg_par_4_score
                ) / golfer_stats.num_par_4_holes
                golfer_stats.net_scoring.avg_par_4_score += (
                    hole_result.net_score - golfer_stats.net_scoring.avg_par_4_score
                ) / golfer_stats.num_par_4_holes
            elif hole.par == 5:
                golfer_stats.num_par_5_holes += 1
                golfer_stats.gross_scoring.avg_par_5_score += (
                    hole_result.gross_score - golfer_stats.gross_scoring.avg_par_5_score
                ) / golfer_stats.num_par_5_holes
                golfer_stats.net_scoring.avg_par_5_score += (
                    hole_result.net_score - golfer_stats.net_scoring.avg_par_5_score
                ) / golfer_stats.num_par_5_holes

        # Gross scoring (round)
        golfer_stats.gross_scoring.avg_score += (
            gross_score - golfer_stats.gross_scoring.avg_score
        ) / golfer_stats.num_rounds
        golfer_stats.gross_scoring.avg_score_to_par += (
            (gross_score - par) - golfer_stats.gross_scoring.avg_score_to_par
        ) / golfer_stats.num_rounds

        # Net scoring (round)
        golfer_stats.net_scoring.avg_score += (
            net_score - golfer_stats.net_scoring.avg_score
        ) / golfer_stats.num_rounds
        golfer_stats.net_scoring.avg_score_to_par += (
            (net_score - par) - golfer_stats.net_scoring.avg_score_to_par
        ) / golfer_stats.num_rounds

    return golfer_stats


def get_by_id(session: Session, golfer_id: int) -> Golfer | None:
    """Get a golfer by ID from the database."""
    return session.get(Golfer, golfer_id)


def update_golfer(
    session: Session, golfer_id: int, golfer_update: GolferUpdate
) -> Golfer | None:
    """Update golfer information in the database.

    Parameters
    ----------
    session : Session
        Database session.
    golfer_id : int
        ID of golfer to update.
    golfer_update : GolferUpdate
        Data model containing fields to update.

    Returns
    -------
    Golfer | None
        Updated Golfer instance, or None if golfer not found.
    """
    golfer_db = get_by_id(session, golfer_id)
    if golfer_db is None:
        return None

    update_data = golfer_update.model_dump(exclude_unset=True)
    for key, value in update_data.items():
        setattr(golfer_db, key, value)

    session.add(golfer_db)
    session.flush()
    session.refresh(golfer_db)
    return golfer_db


def create_golfer(session: Session, golfer: GolferCreate) -> Golfer:
    """Create a new golfer in the database."""
    golfer_db = Golfer.model_validate(golfer)
    session.add(golfer_db)
    session.flush()
    session.refresh(golfer_db)
    return golfer_db


def delete_golfer(session: Session, golfer_id: int) -> Golfer | None:
    """Delete a golfer from the database by ID."""
    golfer_db = get_by_id(session, golfer_id)
    if golfer_db is None:
        return None
    session.delete(golfer_db)
    session.flush()
    return golfer_db


def get_all(session: Session) -> list[Golfer]:
    """Retrieve all golfers from the database."""
    return list(session.exec(select(Golfer)).all())


def get_ids(session: Session, offset: int = 0, limit: int = 100) -> list[int]:
    """Retrieve paginated list of golfer IDs."""
    return list(session.exec(select(Golfer.id).offset(offset).limit(limit)).all())


def get_golfer_year_joined(session: Session, golfer_id: int) -> int | None:
    """Determines year golfer joined league based on oldest round in database."""
    oldest_round_date = session.exec(
        select(Round.date_played)
        .join(RoundGolferLink, onclause=RoundGolferLink.round_id == Round.id)
        .where(RoundGolferLink.golfer_id == golfer_id)
        .order_by(Round.date_played)
        .limit(1)
    ).one_or_none()
    if not oldest_round_date:
        return None
    return oldest_round_date.year


def get_golfers(
    session: Session,
    golfer_ids: list[int],
    min_date: datetime = datetime(
        datetime.now(timezone.utc).year - 2, 1, 1, tzinfo=timezone.utc
    ),
    max_date: datetime = datetime(
        datetime.now(timezone.utc).year,
        datetime.now(timezone.utc).month,
        datetime.now(timezone.utc).day,
        tzinfo=timezone.utc,
    )
    + timedelta(days=1),
    include_scoring_record: bool = False,
    use_legacy_handicapping: bool = False,
) -> list[GolferData]:
    """Retrieves golfer data for the given golfers."""
    golfer_query_data = session.exec(select(Golfer).where(Golfer.id.in_(golfer_ids)))
    golfer_data = [
        GolferData(
            golfer_id=golfer.id,
            name=golfer.name,
            email=golfer.email,
            phone=golfer.phone,
            affiliation=golfer.affiliation,
            member_since=get_golfer_year_joined(session=session, golfer_id=golfer.id),
            handicap_index_data=_get_handicap_index_data(
                session=session,
                golfer_id=golfer.id,
                min_date=min_date,
                max_date=max_date,
                limit=10,
                include_rounds=include_scoring_record,
                use_legacy_handicapping=use_legacy_handicapping,
            ),
        )
        for golfer in golfer_query_data
    ]
    return golfer_data


def get_golfer_team_data(
    session: Session, golfer_ids: list[int], year: int | None = None
) -> list[GolferTeamData]:
    """Retrieves team golfer data for the given golfers."""
    if year:  # filter results by year
        flight_team_data = session.exec(
            select(TeamGolferLink, Team, Golfer, Division, Flight)
            .join(Team, onclause=TeamGolferLink.team_id == Team.id)
            .join(Golfer, onclause=TeamGolferLink.golfer_id == Golfer.id)
            .join(Division, onclause=TeamGolferLink.division_id == Division.id)
            .join(
                FlightDivisionLink,
                onclause=FlightDivisionLink.division_id == Division.id,
            )
            .join(Flight, onclause=FlightDivisionLink.flight_id == Flight.id)
            .where(Flight.year == year)
            .where(TeamGolferLink.golfer_id.in_(golfer_ids))
        ).all()
        tournament_team_data = session.exec(
            select(TeamGolferLink, Team, Golfer, Division, Tournament)
            .join(Team, onclause=TeamGolferLink.team_id == Team.id)
            .join(Golfer, onclause=TeamGolferLink.golfer_id == Golfer.id)
            .join(Division, onclause=TeamGolferLink.division_id == Division.id)
            .join(
                TournamentDivisionLink,
                onclause=TournamentDivisionLink.division_id == Division.id,
            )
            .join(
                Tournament,
                onclause=TournamentDivisionLink.tournament_id == Tournament.id,
            )
            .where(Tournament.year == year)
            .where(TeamGolferLink.golfer_id.in_(golfer_ids))
        ).all()
    else:  # no filtering
        flight_team_data = session.exec(
            select(TeamGolferLink, Team, Golfer, Division, Flight)
            .join(Team, onclause=TeamGolferLink.team_id == Team.id)
            .join(Golfer, onclause=TeamGolferLink.golfer_id == Golfer.id)
            .join(Division, onclause=TeamGolferLink.division_id == Division.id)
            .join(
                FlightDivisionLink,
                onclause=FlightDivisionLink.division_id == Division.id,
            )
            .join(Flight, onclause=FlightDivisionLink.flight_id == Flight.id)
            .where(TeamGolferLink.golfer_id.in_(golfer_ids))
        ).all()
        tournament_team_data = session.exec(
            select(TeamGolferLink, Team, Golfer, Division, Tournament)
            .join(Team, onclause=TeamGolferLink.team_id == Team.id)
            .join(Golfer, onclause=TeamGolferLink.golfer_id == Golfer.id)
            .join(Division, onclause=TeamGolferLink.division_id == Division.id)
            .join(
                TournamentDivisionLink,
                onclause=TournamentDivisionLink.division_id == Division.id,
            )
            .join(
                Tournament,
                onclause=TournamentDivisionLink.tournament_id == Tournament.id,
            )
            .where(TeamGolferLink.golfer_id.in_(golfer_ids))
        ).all()
    golfer_team_data = [
        GolferTeamData(
            team_id=team_golfer_link.team_id,
            golfer_id=golfer.id,
            golfer_name=golfer.name,
            golfer_email=golfer.email,
            flight_id=flight.id,
            flight_name=flight.name,
            division_id=division.id,
            division_name=division.name,
            team_name=team.name,
            role=team_golfer_link.role,
            year=flight.year,
            handicap_index=golfer.handicap_index,
            handicap_index_updated=(
                golfer.handicap_index_updated.astimezone()
                .replace(microsecond=0)
                .isoformat()
                if golfer.handicap_index_updated
                else None
            ),
        )
        for team_golfer_link, team, golfer, division, flight in flight_team_data
    ]
    golfer_team_data.extend(
        [
            GolferTeamData(
                team_id=team_golfer_link.team_id,
                golfer_id=golfer.id,
                golfer_name=golfer.name,
                golfer_email=golfer.email,
                tournament_id=tournament.id,
                tournament_name=tournament.name,
                division_id=division.id,
                division_name=division.name,
                team_name=team.name,
                role=team_golfer_link.role,
                year=tournament.year,
                handicap_index=golfer.handicap_index,
                handicap_index_updated=(
                    golfer.handicap_index_updated.astimezone()
                    .replace(microsecond=0)
                    .isoformat()
                    if golfer.handicap_index_updated
                    else None
                ),
            )
            for team_golfer_link, team, golfer, division, tournament in tournament_team_data
        ]
    )
    return golfer_team_data


def _get_handicap_index_data(**kwargs):
    # Imported here to avoid an import cycle (app.tasks.handicaps uses this
    # module). A repository shouldn't depend on a task; see #302.
    from app.tasks.handicaps import get_handicap_index_data

    return get_handicap_index_data(**kwargs)
