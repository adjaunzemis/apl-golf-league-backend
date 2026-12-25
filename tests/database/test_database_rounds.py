from datetime import datetime, timezone

import pytest
from sqlalchemy.exc import NoResultFound
from sqlmodel import Session

from app.database import courses as db_courses
from app.database import rounds as db_rounds
from app.models.golfer import Golfer, GolferAffiliation
from app.models.hole_result import HoleResult, HoleResultCreate, HoleResultUpdate
from app.models.match_round_link import MatchRoundLink
from app.models.round import Round, RoundType, RoundUpdate, ScoringType
from app.models.round_golfer_link import RoundGolferLink
from app.models.team_golfer_link import TeamRole
from app.models.tournament_round_link import TournamentRoundLink
from app.utilities.apl_legacy_handicap_system import APLLegacyHandicapSystem
from tests.league_fixture import League


# Rounds are named by their position in the created list; None is an id that
# doesn't exist
@pytest.mark.usefixtures("base_records")
@pytest.mark.parametrize(
    "num_rounds, queried, found",
    [
        (1, [0], [0]),
        (3, [1, 2], [1, 2]),
        (5, [None], []),
        (5, [1, None], [1]),
    ],
)
def test_get_rounds_by_id(
    session: Session, num_rounds: int, queried: list[int | None], found: list[int]
):
    rounds: list[Round] = []
    for _ in range(num_rounds):
        rnd = Round(
            tee_id=1,
            type=RoundType.FLIGHT,
            scoring_type=ScoringType.INDIVIDUAL,
            date_played=datetime(2024, 1, 1, tzinfo=timezone.utc),
            date_updated=datetime.now(timezone.utc),
        )
        session.add(rnd)
        rounds.append(rnd)
    session.flush()

    query_ids = [99999 if n is None else rounds[n].id for n in queried]
    rounds_db = db_rounds.get_rounds_by_id(session=session, round_ids=query_ids)

    assert sorted(r.id for r in rounds_db) == sorted(rounds[n].id for n in found)


def _score_differential(rating: float, slope: int, adjusted_gross: int) -> float:
    return APLLegacyHandicapSystem().compute_score_differential(
        rating, slope, adjusted_gross
    )


def test_get_hole_results_for_rounds_sorted(session: Session, league: League):
    hole_results = db_rounds.get_hole_results_for_rounds(
        session, round_ids=[league.away_round_id, league.home_round_id]
    )

    # Ordered by round, then hole number (holes were inserted out of order)
    assert [(h.round_id, h.number) for h in hole_results] == [
        (league.home_round_id, 1),
        (league.home_round_id, 2),
        (league.home_round_id, 3),
        (league.away_round_id, 1),
        (league.away_round_id, 2),
        (league.away_round_id, 3),
    ]
    assert [h.par for h in hole_results[:3]] == [4, 3, 5]
    assert [h.gross_score for h in hole_results[:3]] == [3, 3, 7]


def test_get_hole_results_for_rounds_empty(session: Session, league: League):
    assert db_rounds.get_hole_results_for_rounds(session, round_ids=[]) == []


def test_get_flight_rounds(session: Session, league: League):
    rounds = db_rounds.get_flight_rounds(session, round_ids=[league.home_round_id])

    assert len(rounds) == 1
    rnd = rounds[0]
    assert rnd.round_id == league.home_round_id
    assert rnd.match_id == league.match_id
    assert rnd.team_id == league.home_team_id
    assert rnd.team_name == "Home Team"
    assert rnd.round_type == RoundType.FLIGHT
    assert rnd.golfer_id == league.home_golfer_id
    assert rnd.golfer_name == "Home Golfer"
    assert rnd.golfer_playing_handicap == 4
    assert rnd.course_id == league.course_id
    assert rnd.course_name == "Test Course"
    assert rnd.track_name == "Front"
    assert rnd.tee_id == league.mens_tee_id
    assert rnd.tee_name == "Blue"
    assert rnd.tee_color == "blue"
    assert [h.number for h in rnd.holes] == [1, 2, 3]
    assert rnd.tee_par == 12
    assert rnd.gross_score == 13
    assert rnd.adjusted_gross_score == 13
    assert rnd.net_score == 13
    assert rnd.score_differential == _score_differential(35.5, 125, 13)


def test_get_flight_rounds_excludes_non_match_rounds(session: Session, league: League):
    assert (
        db_rounds.get_flight_rounds(session, round_ids=[league.tournament_round_id])
        == []
    )


def test_get_rounds_for_matches(session: Session, league: League):
    rounds = db_rounds.get_rounds_for_matches(session, match_ids=[league.match_id])
    assert {r.round_id for r in rounds} == {league.home_round_id, league.away_round_id}
    assert db_rounds.get_rounds_for_matches(session, match_ids=[99999]) == []


def test_get_tournament_rounds(session: Session, league: League):
    rounds = db_rounds.get_tournament_rounds(
        session,
        tournament_id=league.tournament_id,
        round_ids=[league.tournament_round_id],
    )

    assert len(rounds) == 1
    rnd = rounds[0]
    assert rnd.round_id == league.tournament_round_id
    assert rnd.match_id is None
    assert rnd.team_id == league.tournament_team_id
    assert rnd.team_name == "Tee Party"
    assert rnd.round_type == RoundType.TOURNAMENT
    assert rnd.golfer_id == league.tournament_golfer_id
    assert rnd.golfer_playing_handicap == 12
    assert rnd.role == TeamRole.CAPTAIN
    assert rnd.tee_id == league.ladies_tee_id
    assert rnd.tee_color == "none"  # tee has no color
    assert [h.number for h in rnd.holes] == [1, 2, 3]
    assert rnd.gross_score == 14
    assert rnd.score_differential == _score_differential(34.0, 118, 14)


def test_get_tournament_rounds_filters_by_golfer(session: Session, league: League):
    kwargs = dict(
        tournament_id=league.tournament_id, round_ids=[league.tournament_round_id]
    )
    assert (
        len(
            db_rounds.get_tournament_rounds(
                session, golfer_id=league.tournament_golfer_id, **kwargs
            )
        )
        == 1
    )
    assert (
        db_rounds.get_tournament_rounds(
            session, golfer_id=league.home_golfer_id, **kwargs
        )
        == []
    )


def test_get_tournament_rounds_wrong_tournament(session: Session, league: League):
    assert (
        db_rounds.get_tournament_rounds(
            session, tournament_id=99999, round_ids=[league.tournament_round_id]
        )
        == []
    )


def test_get_rounds_for_tournament(session: Session, league: League):
    rounds = db_rounds.get_rounds_for_tournament(
        session, tournament_id=league.tournament_id
    )
    assert [r.round_id for r in rounds] == [league.tournament_round_id]
    assert db_rounds.get_rounds_for_tournament(session, tournament_id=99999) == []


def test_get_tournament_round_golfer_links(session: Session, league: League):
    partner = Golfer(name="Partner", affiliation=GolferAffiliation.APL_EMPLOYEE)
    session.add(partner)
    session.flush()
    db_rounds.add_round_golfer(
        session, league.tournament_round_id, partner.id, playing_handicap=None
    )

    def golfers(tee_id: int, golfer_ids: list[int], tournament_id: int):
        links = db_rounds.get_tournament_round_golfer_links(
            session, tournament_id=tournament_id, tee_id=tee_id, golfer_ids=golfer_ids
        )
        return [(link.round_id, link.golfer_id) for link in links]

    # Every golfer of a matching round, not only the one asked about
    assert golfers(
        league.ladies_tee_id, [league.tournament_golfer_id], league.tournament_id
    ) == sorted(
        [
            (league.tournament_round_id, league.tournament_golfer_id),
            (league.tournament_round_id, partner.id),
        ]
    )
    assert golfers(league.mens_tee_id, [partner.id], league.tournament_id) == []
    assert (
        golfers(league.ladies_tee_id, [league.home_golfer_id], league.tournament_id)
        == []
    )
    assert golfers(league.ladies_tee_id, [partner.id], 99999) == []


def test_create_tournament_round_records(session: Session, league: League):
    rnd = db_rounds.create_round(
        session,
        Round(
            tee_id=league.mens_tee_id,
            type=RoundType.TOURNAMENT,
            scoring_type=ScoringType.INDIVIDUAL,
            date_played=datetime(2024, 7, 1, tzinfo=timezone.utc),
            date_updated=datetime(2024, 7, 1, tzinfo=timezone.utc),
        ),
    )
    assert rnd.id is not None

    link = db_rounds.add_round_to_tournament(session, league.tournament_id, rnd.id)
    assert (link.tournament_id, link.round_id) == (league.tournament_id, rnd.id)

    golfer = db_rounds.add_round_golfer(
        session, round_id=rnd.id, golfer_id=league.home_golfer_id, playing_handicap=7
    )
    assert golfer.playing_handicap == 7

    hole = db_courses.get_holes_by_tee_id(session, league.mens_tee_id)[0]
    db_rounds.add_hole_result(
        session,
        HoleResult(
            round_id=rnd.id,
            hole_id=hole.id,
            handicap_strokes=0,
            gross_score=4,
            adjusted_gross_score=4,
            net_score=4,
        ),
    )
    (result,) = db_rounds.get_hole_results_for_rounds(session, round_ids=[rnd.id])
    assert result.gross_score == 4

    # Nothing is committed
    session.rollback()
    assert session.get(Round, rnd.id) is None
    assert session.get(TournamentRoundLink, (league.tournament_id, rnd.id)) is None


def test_get_hole(session: Session, league: League):
    hole = db_courses.get_holes_by_tee_id(session, league.mens_tee_id)[0]
    assert db_courses.get_hole(session, hole.id).id == hole.id
    assert db_courses.get_hole(session, 99999) is None


def test_find_match_rounds(session: Session, league: League):
    rounds = db_rounds.find_match_rounds(session, league.match_id)
    assert {r.id for r in rounds} == {league.home_round_id, league.away_round_id}
    assert db_rounds.find_match_rounds(session, 99999) == []


def test_add_round_to_match(session: Session, league: League):
    link = db_rounds.add_round_to_match(
        session,
        match_id=league.match_id,
        round_id=league.tournament_round_id,
        team_id=league.home_team_id,
    )
    assert (link.match_id, link.round_id, link.team_id) == (
        league.match_id,
        league.tournament_round_id,
        league.home_team_id,
    )
    assert league.tournament_round_id in {
        r.id for r in db_rounds.find_match_rounds(session, league.match_id)
    }

    session.rollback()  # not committed
    assert (
        session.get(MatchRoundLink, (league.match_id, league.tournament_round_id))
        is None
    )


def test_get_round_ids_and_types(session: Session, league: League):
    everything = dict(db_rounds.get_round_ids_and_types(session))
    assert everything == {
        league.home_round_id: RoundType.FLIGHT,
        league.away_round_id: RoundType.FLIGHT,
        league.tournament_round_id: RoundType.TOURNAMENT,
    }
    by_golfer = db_rounds.get_round_ids_and_types(
        session, golfer_id=league.home_golfer_id
    )
    assert [round_id for round_id, _ in by_golfer] == [league.home_round_id]
    assert len(db_rounds.get_round_ids_and_types(session, year=2024)) == 3
    assert db_rounds.get_round_ids_and_types(session, year=2023) == []
    assert (
        db_rounds.get_round_ids_and_types(
            session, golfer_id=league.home_golfer_id, year=2023
        )
        == []
    )


def test_get_tournament_id_for_round(session: Session, league: League):
    assert (
        db_rounds.get_tournament_id_for_round(session, league.tournament_round_id)
        == league.tournament_id
    )
    with pytest.raises(NoResultFound):
        db_rounds.get_tournament_id_for_round(session, league.home_round_id)


def test_get_update_delete_round(session: Session, league: League):
    assert db_rounds.get_round(session, league.home_round_id).id == league.home_round_id
    assert db_rounds.get_round(session, 99999) is None

    updated = db_rounds.update_round(
        session, league.home_round_id, RoundUpdate(type=RoundType.PLAYOFF)
    )
    assert updated.type == RoundType.PLAYOFF
    assert db_rounds.update_round(session, 99999, RoundUpdate()) is None
    assert db_rounds.delete_round(session, 99999) is None


def test_hole_result_crud(session: Session, league: League):
    existing = db_rounds.get_hole_results(session, limit=2)
    assert len(existing) == 2
    assert len(db_rounds.get_hole_results(session, offset=8)) == 1

    created = db_rounds.create_hole_result(
        session,
        HoleResultCreate(
            round_id=league.tournament_round_id,
            hole_id=existing[0].hole_id,
            handicap_strokes=1,
            gross_score=5,
            adjusted_gross_score=5,
            net_score=4,
        ),
    )
    assert db_rounds.get_hole_result(session, created.id).net_score == 4

    updated = db_rounds.update_hole_result(
        session, created.id, HoleResultUpdate(net_score=3)
    )
    assert updated.net_score == 3
    assert updated.gross_score == 5  # unset fields unchanged
    assert db_rounds.update_hole_result(session, 99999, HoleResultUpdate()) is None

    assert db_rounds.delete_hole_result(session, created.id).id == created.id
    assert db_rounds.get_hole_result(session, created.id) is None
    assert db_rounds.delete_hole_result(session, 99999) is None


def test_round_golfer_links(session: Session, league: League):
    (link,) = db_rounds.get_round_golfer_links(session, league.home_round_id)
    assert (link.golfer_id, link.playing_handicap) == (league.home_golfer_id, 4)

    db_rounds.set_round_golfer_playing_handicap(session, link, 9)
    new_link = db_rounds.replace_round_golfer(
        session, link, league.tournament_golfer_id
    )
    assert (new_link.golfer_id, new_link.playing_handicap) == (
        league.tournament_golfer_id,
        9,
    )
    assert [
        lnk.golfer_id
        for lnk in db_rounds.get_round_golfer_links(session, league.home_round_id)
    ] == [league.tournament_golfer_id]

    # Nothing is committed
    session.rollback()
    session.expire_all()
    restored = session.get(
        RoundGolferLink, (league.home_round_id, league.home_golfer_id)
    )
    assert restored.playing_handicap == 4


def test_get_rounds_with_golfer_links_since(session: Session, league: League):
    rows = db_rounds.get_rounds_with_golfer_links_since(
        session, datetime(2024, 1, 1, tzinfo=timezone.utc)
    )
    assert {(rnd.id, golfer.id) for rnd, _, golfer in rows} == {
        (league.home_round_id, league.home_golfer_id),
        (league.away_round_id, league.away_golfer_id),
        (league.tournament_round_id, league.tournament_golfer_id),
    }
    assert (
        db_rounds.get_rounds_with_golfer_links_since(
            session, datetime(2025, 1, 1, tzinfo=timezone.utc)
        )
        == []
    )


def test_get_rounds_with_golfer_links_before_max_date(session: Session, league: League):
    # The fixture's rounds are all played on 2024-06-01
    assert (
        db_rounds.get_rounds_with_golfer_links_since(
            session,
            datetime(2024, 1, 1, tzinfo=timezone.utc),
            max_date=datetime(2024, 6, 1, tzinfo=timezone.utc),
        )
        == []
    )
    rows = db_rounds.get_rounds_with_golfer_links_since(
        session,
        datetime(2024, 1, 1, tzinfo=timezone.utc),
        max_date=datetime(2025, 1, 1, tzinfo=timezone.utc),
    )
    assert len(rows) == 3


def test_get_hole_result_records(session: Session, league: League):
    records = db_rounds.get_hole_result_records(session, league.home_round_id)
    assert sorted(r.gross_score for r in records) == [3, 3, 7]
    assert db_rounds.get_hole_result_records(session, 99999) == []


# --- Hole results by round (#382) -----------------------------------------------


def test_get_hole_results_by_round(session: Session, league: League):
    by_round = db_rounds.get_hole_results_by_round(
        session, [league.home_round_id, league.tournament_round_id]
    )
    assert set(by_round) == {league.home_round_id, league.tournament_round_id}
    home = by_round[league.home_round_id]
    assert [h.number for h in home] == [1, 2, 3]
    assert [h.gross_score for h in home] == [3, 3, 7]


def test_get_hole_results_by_round_empty(session: Session, league: League):
    assert db_rounds.get_hole_results_by_round(session, []) == {}
    assert db_rounds.get_hole_results_by_round(session, [99999]) == {}
