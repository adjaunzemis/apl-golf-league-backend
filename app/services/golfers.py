"""Golfer registration rules: name validation and duplicate detection."""

import re
from dataclasses import dataclass
from datetime import datetime

from rapidfuzz import fuzz
from sqlmodel import Session

from app.database import golfers as db_golfers
from app.database import rounds as db_rounds
from app.database import seasons as db_seasons
from app.exceptions import ConflictError, NotFoundError, ValidationError
from app.models.composite import GolferData
from app.models.golfer import (
    Golfer,
    GolferCreate,
    GolferListItem,
    GolferStatistics,
    GolferUpdate,
)
from app.services import handicaps as handicaps_service
from app.utilities.dates import LEAGUE_TIMEZONE, utc_now
from app.utilities.golfer_statistics import add_round

NAME_MIN_LENGTH = 3
NAME_MAX_LENGTH = 25
NAME_PATTERN = re.compile(r"[a-zA-Z0-9\s\-\']+")

# A new or renamed golfer is rejected when another golfer's name is at least
# this similar (0-1, see score_name).
NAME_CONFLICT_THRESHOLD = 0.9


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


def score_name(a: str, b: str) -> float:
    """
    Returns similarity score in [0, 1].
    token_sort_ratio handles word order differences well.
    """
    return fuzz.token_sort_ratio(a, b) / 100.0


def find_exact_matches(normalized_name: str, candidates: list[Golfer]) -> list[Golfer]:
    """Candidates whose normalized name equals `normalized_name`."""
    return [g for g in candidates if normalize_name(g.name) == normalized_name]


def find_fuzzy_matches(
    input_name: str, candidates: list[Golfer], threshold: float = 0.7, limit: int = 5
) -> list[NameMatch]:
    """Candidates at least `threshold` similar to `input_name`, best first."""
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
    candidates = [g for g in db_golfers.get_all(session) if g.id != exclude_golfer_id]

    # 1. Exact match check
    exact = find_exact_matches(normalize_name(name), candidates)
    if exact:
        return NameCheckResult(
            is_unique=False,
            exact_matches=[NameMatch(id=g.id, name=g.name, score=1.0) for g in exact],
            possible_matches=[],
        )

    # 2. Fuzzy match check
    fuzzy_matches = find_fuzzy_matches(name, candidates, threshold=fuzzy_threshold)

    # 3. Decision logic
    is_unique = not (fuzzy_matches and fuzzy_matches[0].score >= hard_block_threshold)
    return NameCheckResult(
        is_unique=is_unique, exact_matches=[], possible_matches=fuzzy_matches
    )


def validate_golfer_name(
    session: Session, name: str, exclude_golfer_id: int | None = None
) -> str:
    """Returns the name in title case.

    Raises ValidationError for a malformed name and ConflictError when another
    golfer (other than `exclude_golfer_id`) has the same or a very similar name.
    """
    if len(name) < NAME_MIN_LENGTH:
        raise ValidationError(
            f"Invalid golfer name, too short (min: {NAME_MIN_LENGTH} characters)"
        )
    if len(name) > NAME_MAX_LENGTH:
        raise ValidationError(
            f"Invalid golfer name, too long (max: {NAME_MAX_LENGTH} characters)"
        )
    if not NAME_PATTERN.fullmatch(name):
        raise ValidationError("Invalid characters in golfer name")

    formatted_name = name.title()
    name_check = check_golfer_name_uniqueness(
        session=session,
        name=formatted_name,
        hard_block_threshold=NAME_CONFLICT_THRESHOLD,
        exclude_golfer_id=exclude_golfer_id,
    )
    if not name_check.is_unique:
        raise ConflictError(
            "Invalid golfer registration, golfer with name "
            f"'{formatted_name}' already exists"
        )
    return formatted_name


def create_golfer(session: Session, golfer: GolferCreate) -> Golfer:
    """Validates and saves a new golfer."""
    name = validate_golfer_name(session=session, name=golfer.name)
    if golfer.affiliation is None:
        raise ValidationError("Invalid golfer registration, affiliation is required")
    if golfer.email is None:
        raise ValidationError("Invalid golfer registration, email is required")

    golfer_db = db_golfers.create_golfer(
        session=session, golfer=golfer.model_copy(update={"name": name})
    )
    session.commit()
    session.refresh(golfer_db)
    return golfer_db


def update_golfer(
    session: Session, golfer_id: int, golfer_update: GolferUpdate
) -> Golfer:
    """Validates and saves changes to a golfer.

    Raises NotFoundError if the golfer doesn't exist.
    """
    if db_golfers.get_by_id(session, golfer_id) is None:
        raise NotFoundError("Golfer not found")

    if golfer_update.name is not None:
        name = validate_golfer_name(
            session=session, name=golfer_update.name, exclude_golfer_id=golfer_id
        )
        golfer_update = golfer_update.model_copy(update={"name": name})

    golfer_db = db_golfers.update_golfer(
        session=session, golfer_id=golfer_id, golfer_update=golfer_update
    )
    session.commit()
    session.refresh(golfer_db)
    return golfer_db


def delete_golfer(session: Session, golfer_id: int) -> None:
    """Raises NotFoundError if the golfer doesn't exist."""
    if db_golfers.delete_golfer(session=session, golfer_id=golfer_id) is None:
        raise NotFoundError("Golfer not found")
    session.commit()


def list_golfers(session: Session, year: int | None = None) -> list[GolferListItem]:
    """Every golfer, each saying whether they're active in the year: by default
    the active season's, or this year's when no season is active (#485)."""
    if year is None:
        season = db_seasons.get_active_season(session)
        year = season.year if season else utc_now().astimezone(LEAGUE_TIMEZONE).year
    active = db_golfers.get_active_ids(session, year)
    return [
        GolferListItem(**golfer.model_dump(), active=golfer.id in active)
        for golfer in db_golfers.get_all(session)
    ]


def get_golfers_data(
    session: Session,
    golfer_ids: list[int],
    min_date: datetime,
    max_date: datetime,
    include_scoring_record: bool = False,
    use_legacy_handicapping: bool = False,
) -> list[GolferData]:
    """The golfers with their year joined and handicap index data (from up to
    10 rounds between min_date and max_date)."""
    return [
        GolferData(
            golfer_id=golfer.id,
            name=golfer.name,
            email=golfer.email,
            phone=golfer.phone,
            affiliation=golfer.affiliation,
            member_since=db_golfers.get_golfer_year_joined(
                session=session, golfer_id=golfer.id
            ),
            handicap_index_data=handicaps_service.get_handicap_index_data(
                session=session,
                golfer_id=golfer.id,
                min_date=min_date,
                max_date=max_date,
                limit=10,
                include_rounds=include_scoring_record,
                use_legacy_handicapping=use_legacy_handicapping,
            ),
        )
        for golfer in db_golfers.get_by_ids(session, golfer_ids)
    ]


def get_golfer_data(
    session: Session, golfer_id: int, min_date: datetime, max_date: datetime
) -> GolferData:
    """One golfer with their scoring record. Raises NotFoundError if missing."""
    golfers = get_golfers_data(
        session,
        golfer_ids=[golfer_id],
        min_date=min_date,
        max_date=max_date,
        include_scoring_record=True,
        use_legacy_handicapping=False,
    )
    if not golfers:
        raise NotFoundError("Golfer not found")
    return golfers[0]


def get_statistics(
    session: Session, golfer_id: int, year: int | None = None
) -> GolferStatistics:
    """Scoring statistics over the golfer's individual rounds, optionally for one
    year.

    Raises NotFoundError if the golfer doesn't exist.
    """
    golfer = db_golfers.get_by_id(session, golfer_id)
    if golfer is None:
        raise NotFoundError("Golfer not found")

    rounds = db_golfers.get_individual_rounds(session, golfer_id)
    if year is not None:
        rounds = [r for r in rounds if r.date_played.year == year]
    holes = db_rounds.get_hole_results_by_round(session, [r.id for r in rounds])

    stats = GolferStatistics(golfer_id=golfer.id, golfer_name=golfer.name)
    for rnd in rounds:
        add_round(stats, holes.get(rnd.id, []))
    return stats
