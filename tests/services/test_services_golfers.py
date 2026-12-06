from datetime import datetime, timezone

import pytest
from sqlmodel import Session, select

from app.exceptions import ConflictError, NotFoundError, ValidationError
from app.models.golfer import Golfer, GolferAffiliation, GolferCreate, GolferUpdate
from app.services import golfers as golfers_service
from tests.league_fixture import League


def add_golfer(session: Session, name: str) -> Golfer:
    golfer = Golfer(name=name, affiliation=GolferAffiliation.APL_EMPLOYEE)
    session.add(golfer)
    session.commit()
    return golfer


def golfer_names(session: Session) -> list[str]:
    return sorted(g.name for g in session.exec(select(Golfer)).all())


# --- Name matching ---------------------------------------------------------------


@pytest.mark.parametrize(
    "input_name, expected",
    [
        ("  John  Doe  ", "john doe"),
        ("Jane Smith", "jane smith"),
        ("BOB", "bob"),
        ("  Multiple   Spaces  ", "multiple spaces"),
    ],
)
def test_normalize_name(input_name: str, expected: str):
    assert golfers_service.normalize_name(input_name) == expected


@pytest.mark.parametrize(
    "search_name, expected_names",
    [
        ("john doe", ["John Doe"]),
        ("  JOHN  DOE  ", ["John Doe"]),
        ("nonexistent", []),
        ("jane smith", ["Jane Smith"]),
    ],
)
def test_find_exact_matches(search_name: str, expected_names: list[str]):
    candidates = [Golfer(id=1, name="John Doe"), Golfer(id=2, name="Jane Smith")]

    # find_exact_matches expects normalized input
    normalized_search = golfers_service.normalize_name(search_name)
    matches = golfers_service.find_exact_matches(normalized_search, candidates)
    assert [g.name for g in matches] == expected_names


@pytest.mark.parametrize(
    "name_a, name_b, expected_score",
    [
        ("john doe", "doe john", 1.0),
        ("john doe", "john doe", 1.0),
        ("john doe", "jane doe", 0.75),  # RapidFuzz score for this pair
    ],
)
def test_score_name(name_a: str, name_b: str, expected_score: float):
    assert golfers_service.score_name(name_a, name_b) == pytest.approx(
        expected_score, abs=0.01
    )


@pytest.mark.parametrize(
    "query_name, threshold, expected_matches_count",
    [
        ("Jon Doe", 0.8, 1),
        ("Jane Smith", 0.8, 0),
    ],
)
def test_find_fuzzy_matches(
    query_name: str, threshold: float, expected_matches_count: int
):
    candidates = [Golfer(id=1, name="John Doe")]
    matches = golfers_service.find_fuzzy_matches(
        query_name, candidates, threshold=threshold
    )
    assert len(matches) == expected_matches_count
    if expected_matches_count > 0:
        assert matches[0].name == "John Doe"


def test_find_fuzzy_matches_best_first_and_limited():
    candidates = [
        Golfer(id=i, name=name)
        for i, name in enumerate(
            ["John Dow", "John Doe", "Jon Doe", "Joan Doe", "John Do", "Johnny Doe"]
        )
    ]
    matches = golfers_service.find_fuzzy_matches("John Doe", candidates, limit=3)
    assert matches[0].name == "John Doe"
    assert len(matches) == 3
    scores = [m.score for m in matches]
    assert scores == sorted(scores, reverse=True)


@pytest.mark.parametrize(
    "name_to_check, expected_unique, expected_exact_count, expected_fuzzy_count",
    [
        ("John Doe", False, 1, 0),  # Exact match
        ("Jon Doe", False, 0, 1),  # Fuzzy match (high score > 0.85)
        ("Jane Doe", True, 0, 1),  # Fuzzy match (low score < 0.85)
        ("Jane Smith", True, 0, 0),  # Unique
    ],
)
def test_check_golfer_name_uniqueness(
    session: Session,
    name_to_check: str,
    expected_unique: bool,
    expected_exact_count: int,
    expected_fuzzy_count: int,
):
    add_golfer(session, "John Doe")

    result = golfers_service.check_golfer_name_uniqueness(session, name_to_check)
    assert result.is_unique == expected_unique
    assert len(result.exact_matches) == expected_exact_count
    assert len(result.possible_matches) == expected_fuzzy_count


def test_check_golfer_name_uniqueness_exclude_id(session: Session):
    golfer1 = add_golfer(session, "John Doe")
    golfer2 = add_golfer(session, "Jane Smith")

    # Exclude golfer1 itself: "John Doe" should be considered unique
    result_self = golfers_service.check_golfer_name_uniqueness(
        session, "John Doe", exclude_golfer_id=golfer1.id
    )
    assert result_self.is_unique is True
    assert len(result_self.exact_matches) == 0

    # Exclude golfer2: "John Doe" should still be flagged as non-unique
    result_other = golfers_service.check_golfer_name_uniqueness(
        session, "John Doe", exclude_golfer_id=golfer2.id
    )
    assert result_other.is_unique is False
    assert len(result_other.exact_matches) == 1


# --- Validation ------------------------------------------------------------------


@pytest.mark.parametrize(
    "name, error",
    [
        ("Al", "too short"),
        ("A" * 26, "too long"),
        ("Bad@Name", "Invalid characters"),
        ("Tab\tName_", "Invalid characters"),
    ],
)
def test_validate_golfer_name_rejects(session: Session, name: str, error: str):
    with pytest.raises(ValidationError, match=error):
        golfers_service.validate_golfer_name(session, name)


@pytest.mark.parametrize("name", ["Abc", "A" * 25, "O'Neil-Smith 3rd"])
def test_validate_golfer_name_accepts_limits(session: Session, name: str):
    assert golfers_service.validate_golfer_name(session, name) == name.title()


def test_validate_golfer_name_conflict(session: Session):
    add_golfer(session, "John Doe")
    with pytest.raises(ConflictError, match="'Jon Doe' already exists"):
        golfers_service.validate_golfer_name(session, "jon doe")


def test_validate_golfer_name_ignores_excluded_golfer(session: Session):
    golfer = add_golfer(session, "John Doe")
    assert (
        golfers_service.validate_golfer_name(
            session, "jon doe", exclude_golfer_id=golfer.id
        )
        == "Jon Doe"
    )


# --- Writes ----------------------------------------------------------------------


def new_golfer(**overrides) -> GolferCreate:
    return GolferCreate(
        **{
            "name": "john doe",
            "affiliation": GolferAffiliation.APL_EMPLOYEE,
            "email": "john@example.com",
        }
        | overrides
    )


def test_create_golfer_commits(session: Session):
    golfer = new_golfer()
    golfer_db = golfers_service.create_golfer(session, golfer)

    assert golfer_db.id is not None
    assert golfer_db.name == "John Doe"
    assert golfer.name == "john doe"  # the input isn't changed
    session.rollback()
    assert golfer_names(session) == ["John Doe"]


@pytest.mark.parametrize(
    "overrides, error",
    [
        ({"affiliation": None}, "affiliation is required"),
        ({"email": None}, "email is required"),
    ],
)
def test_create_golfer_requires_fields(session: Session, overrides: dict, error: str):
    with pytest.raises(ValidationError, match=error):
        golfers_service.create_golfer(session, new_golfer(**overrides))
    assert golfer_names(session) == []


def test_create_golfer_conflict(session: Session):
    add_golfer(session, "John Doe")
    with pytest.raises(ConflictError):
        golfers_service.create_golfer(session, new_golfer())
    assert golfer_names(session) == ["John Doe"]


def test_update_golfer_commits(session: Session):
    golfer = add_golfer(session, "John Doe")

    update = GolferUpdate(name="jon doe", phone="555-0100")
    golfer_db = golfers_service.update_golfer(session, golfer.id, update)

    assert (golfer_db.name, golfer_db.phone) == ("Jon Doe", "555-0100")
    assert update.name == "jon doe"  # the input isn't changed
    session.rollback()
    session.expire_all()
    stored = session.get(Golfer, golfer.id)
    assert (stored.name, stored.phone) == ("Jon Doe", "555-0100")


def test_update_golfer_leaves_unset_fields(session: Session):
    golfer = Golfer(
        name="John Doe",
        affiliation=GolferAffiliation.APL_EMPLOYEE,
        email="john@example.com",
    )
    session.add(golfer)
    session.commit()

    golfer_db = golfers_service.update_golfer(
        session, golfer.id, GolferUpdate(phone="555-0100")
    )
    assert golfer_db.name == "John Doe"
    assert golfer_db.email == "john@example.com"


def test_update_golfer_not_found(session: Session):
    with pytest.raises(NotFoundError, match="Golfer not found"):
        golfers_service.update_golfer(session, 99999, GolferUpdate(name="Al"))


def test_update_golfer_invalid_name_writes_nothing(session: Session):
    golfer = add_golfer(session, "John Doe")
    with pytest.raises(ValidationError):
        golfers_service.update_golfer(
            session, golfer.id, GolferUpdate(name="Al", phone="555-0100")
        )
    session.rollback()
    session.expire_all()
    assert session.get(Golfer, golfer.id).phone is None


def test_delete_golfer_commits(session: Session):
    golfer = add_golfer(session, "John Doe")
    golfers_service.delete_golfer(session, golfer.id)
    session.rollback()
    assert golfer_names(session) == []


def test_delete_golfer_not_found(session: Session):
    with pytest.raises(NotFoundError, match="Golfer not found"):
        golfers_service.delete_golfer(session, 99999)


# --- Golfer view -----------------------------------------------------------------


def test_get_golfer_data_not_found(session: Session):
    with pytest.raises(NotFoundError, match="Golfer not found"):
        golfers_service.get_golfer_data(
            session,
            99999,
            datetime(2024, 1, 1, tzinfo=timezone.utc),
            datetime(2025, 1, 1, tzinfo=timezone.utc),
        )


def test_get_golfers_data(session: Session):
    golfer = add_golfer(session, "John Doe")
    (data,) = golfers_service.get_golfers_data(
        session,
        [golfer.id, 99999],
        datetime(2024, 1, 1, tzinfo=timezone.utc),
        datetime(2025, 1, 1, tzinfo=timezone.utc),
    )
    assert (data.golfer_id, data.member_since) == (golfer.id, None)
    assert data.handicap_index_data.active_handicap_index is None


# --- Statistics (#382) ----------------------------------------------------------


def test_get_statistics(session: Session, league: League):
    stats = golfers_service.get_statistics(session, league.home_golfer_id)
    assert (stats.golfer_name, stats.num_rounds, stats.num_holes) == (
        "Home Golfer",
        1,
        3,
    )
    assert stats.gross_scoring.avg_score == 13.0


def test_get_statistics_other_year(session: Session, league: League):
    stats = golfers_service.get_statistics(session, league.home_golfer_id, year=2023)
    assert (stats.num_rounds, stats.gross_scoring.avg_score) == (0, 0.0)


def test_get_statistics_golfer_not_found(session: Session):
    with pytest.raises(NotFoundError, match="Golfer not found"):
        golfers_service.get_statistics(session, 99999)
