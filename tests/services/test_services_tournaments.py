from datetime import datetime, timezone

import pytest
from loguru import logger
from sqlmodel import Session, select

from app.exceptions import (
    ConflictError,
    NotFoundError,
    ValidationError,
)
from app.models.golfer import Golfer, GolferAffiliation
from app.models.hole import Hole
from app.models.hole_result import HoleResult
from app.models.round import HoleResultInput, Round, RoundInput
from app.models.round_golfer_link import RoundGolferLink
from app.models.team import Team
from app.models.team_golfer_link import TeamGolferLink, TeamRole
from app.models.tee import Tee
from app.models.tournament import Tournament, TournamentCreate, TournamentInput
from app.services import tournaments as tournaments_service
from app.utilities.handicap_systems import get_handicap_system_for_year
from tests.league_fixture import League, set_playing_handicap


def rounds_input(
    session: Session, league: League, **round_overrides
) -> TournamentInput:
    holes = session.exec(select(Hole).where(Hole.tee_id == league.mens_tee_id)).all()
    round_input = {
        "team_id": league.tournament_team_id,
        "golfer_ids": [league.tournament_golfer_id],
        "course_id": league.course_id,
        "track_id": league.track_id,
        "tee_id": league.mens_tee_id,
        "holes": [HoleResultInput(hole_id=h.id, gross_score=4) for h in holes],
    } | round_overrides
    return TournamentInput(
        tournament_id=league.tournament_id,
        date_played=datetime(2024, 7, 1, tzinfo=timezone.utc),
        rounds=[RoundInput(**round_input)],
    )


def add_golfer(session: Session, name: str = "Partner") -> int:
    golfer = Golfer(name=name, affiliation=GolferAffiliation.APL_EMPLOYEE)
    session.add(golfer)
    session.commit()
    return golfer.id


def round_count(session: Session) -> int:
    session.rollback()
    return len(session.exec(select(Round)).all())


# --- Tournaments ---------------------------------------------------------------


def test_get_tournament_data(league: League, session: Session):
    data = tournaments_service.get_tournament_data(session, league.tournament_id)
    (team,) = data.teams
    assert team.id == league.tournament_team_id
    assert len(team.rounds) == 1


def test_unknown_tournament(league: League, session: Session):
    data = TournamentCreate.model_validate(
        session.get(Tournament, league.tournament_id).model_dump()
    )
    for call in (
        lambda: tournaments_service.get_tournament_data(session, 99999),
        lambda: tournaments_service.delete_tournament(session, 99999),
        lambda: tournaments_service.update_tournament(session, 99999, data),
    ):
        with pytest.raises(NotFoundError, match="Tournament not found"):
            call()


def test_update_tournament_commits(league: League, session: Session):
    tournament = session.get(Tournament, league.tournament_id)
    data = TournamentCreate.model_validate(tournament.model_dump() | {"name": "New"})
    tournaments_service.update_tournament(session, league.tournament_id, data)
    session.rollback()
    session.expire_all()
    assert session.get(Tournament, league.tournament_id).name == "New"


# --- Rounds --------------------------------------------------------------------


def test_post_rounds_commits(league: League, session: Session):
    (summary,) = tournaments_service.post_rounds(session, rounds_input(session, league))
    assert summary.gross_score == 12
    session.rollback()
    assert session.get(Round, summary.round_id) is not None


def test_post_rounds_skips_existing(league: League, session: Session):
    data = rounds_input(session, league, tee_id=league.ladies_tee_id)
    assert tournaments_service.post_rounds(session, data) == []


def test_post_rounds_same_golfers_on_another_tee(league: League, session: Session):
    # The tournament golfer's existing round is on the ladies tee
    (summary,) = tournaments_service.post_rounds(
        session, rounds_input(session, league, tee_id=league.mens_tee_id)
    )
    assert summary.golfer_name == "Tournament Golfer"


def test_post_rounds_golfer_in_another_round_on_tee(league: League, session: Session):
    partner_id = add_golfer(session)
    rounds_before = round_count(session)
    data = rounds_input(
        session,
        league,
        tee_id=league.ladies_tee_id,
        golfer_ids=[partner_id, league.tournament_golfer_id],
    )
    with pytest.raises(
        ConflictError,
        match="Golfer 'Tournament Golfer' already has a different round on this tee "
        "in tournament 'Test Tournament \\(2024\\)'",
    ):
        tournaments_service.post_rounds(session, data)
    assert round_count(session) == rounds_before


def test_post_rounds_group_already_posted(league: League, session: Session):
    partner_id = add_golfer(session)
    data = rounds_input(
        session, league, golfer_ids=[league.tournament_golfer_id, partner_id]
    )
    summaries = tournaments_service.post_rounds(session, data)
    assert {s.golfer_name for s in summaries} == {"Tournament Golfer", "Partner"}
    rounds_after_first = round_count(session)

    # The same group, listed in another order, is skipped
    data.rounds[0].golfer_ids.reverse()
    assert tournaments_service.post_rounds(session, data) == []
    assert round_count(session) == rounds_after_first

    # A subset of the group is a different round
    with pytest.raises(ConflictError, match="'Tournament Golfer' already has"):
        tournaments_service.post_rounds(session, rounds_input(session, league))


def test_post_rounds_golfer_in_two_rounds_of_one_request(
    league: League, session: Session
):
    partner_id = add_golfer(session)
    data = rounds_input(session, league)
    data.rounds.append(
        data.rounds[0].model_copy(
            update={"golfer_ids": [league.tournament_golfer_id, partner_id]}
        )
    )
    rounds_before = round_count(session)
    with pytest.raises(ConflictError, match="'Tournament Golfer' already has"):
        tournaments_service.post_rounds(session, data)
    assert round_count(session) == rounds_before


def test_post_rounds_same_round_twice_in_one_request(league: League, session: Session):
    data = rounds_input(session, league)
    data.rounds.append(data.rounds[0].model_copy())
    summaries = tournaments_service.post_rounds(session, data)
    assert len(summaries) == 1


@pytest.mark.parametrize(
    "golfer_ids, detail",
    [([], "has no golfers"), (None, "lists a golfer more than once")],
)
def test_post_rounds_invalid_golfers(
    league: League, session: Session, golfer_ids: list[int] | None, detail: str
):
    if golfer_ids is None:
        golfer_ids = [league.tournament_golfer_id] * 2
    rounds_before = round_count(session)
    with pytest.raises(
        ValidationError,
        match=f"Round for team \\(id={league.tournament_team_id}\\) {detail}",
    ):
        tournaments_service.post_rounds(
            session, rounds_input(session, league, golfer_ids=golfer_ids)
        )
    assert round_count(session) == rounds_before


def test_post_rounds_locked(league: League, session: Session):
    tournament = session.get(Tournament, league.tournament_id)
    tournament.locked = True
    session.add(tournament)
    session.commit()
    with pytest.raises(ConflictError, match="'Test Tournament \\(2024\\)' is locked"):
        tournaments_service.post_rounds(session, rounds_input(session, league))


@pytest.mark.parametrize(
    "override, detail",
    [
        ({"golfer_ids": [99999]}, r"Golfer \(id=99999\) not found"),
        ({"team_id": 99999}, r"Team \(id=99999\) not found"),
        ({"tee_id": 99999}, r"Tee \(id=99999\) not found"),
        ({"holes": [HoleResultInput(hole_id=99999, gross_score=4)]}, r"Hole"),
    ],
)
def test_post_rounds_missing_record_saves_nothing(
    league: League, session: Session, override: dict, detail: str
):
    rounds_before = len(session.exec(select(Round)).all())
    with pytest.raises(NotFoundError, match=detail):
        tournaments_service.post_rounds(
            session, rounds_input(session, league, **override)
        )
    session.rollback()
    assert len(session.exec(select(Round)).all()) == rounds_before


# --- Handicaps -----------------------------------------------------------------


@pytest.fixture
def log_messages():
    messages: list[str] = []
    handler_id = logger.add(lambda m: messages.append(m.record["message"]))
    yield messages
    logger.remove(handler_id)


def add_scramble_partner(league: League, session: Session) -> int:
    tournament = session.get(Tournament, league.tournament_id)
    tournament.scramble = True
    partner = Golfer(name="Partner", affiliation=GolferAffiliation.APL_EMPLOYEE)
    session.add_all([tournament, partner])
    session.flush()
    session.add(
        TeamGolferLink(
            team_id=league.tournament_team_id,
            golfer_id=partner.id,
            division_id=league.tournament_division_id,
            role=TeamRole.PLAYER,
        )
    )
    session.commit()
    return partner.id


def test_compile_handicaps_individual(league: League, session: Session):
    golfers, teams = tournaments_service.compile_tournament_handicaps(
        session=session, tournament_id=league.tournament_id
    )
    (golfer,) = golfers
    assert (golfer.team, golfer.golfer, golfer.division) == (
        "Tee Party",
        "Tournament Golfer",
        "Forward",
    )
    assert teams == []


def test_compile_handicaps_scramble_team(league: League, session: Session):
    add_scramble_partner(league, session)

    golfers, teams = tournaments_service.compile_tournament_handicaps(
        session=session, tournament_id=league.tournament_id
    )
    assert len(golfers) == 2
    (team,) = teams
    assert team.team == "Tee Party"


@pytest.mark.parametrize("shamble", [False, True])
def test_compile_handicaps_per_tee(league: League, session: Session, shamble):
    """D4: the report shows the playing handicaps stored on the rounds, one per
    tee with the allowance, and the scramble team's per-tee handicaps."""
    partner_id = add_scramble_partner(league, session)
    tournament = session.get(Tournament, league.tournament_id)
    tournament.shamble = shamble
    session.add(tournament)
    for golfer_id, index in ((league.tournament_golfer_id, 20.0), (partner_id, 8.4)):
        golfer = session.get(Golfer, golfer_id)
        golfer.handicap_index = index
        session.add(golfer)
    session.commit()

    golfers, teams = tournaments_service.compile_tournament_handicaps(
        session=session, tournament_id=league.tournament_id
    )

    def on_tee(golfer_ids: list[int], tee_id: int) -> int:
        return tournaments_service.tournament_playing_handicap(
            tournament,
            [session.get(Golfer, g) for g in golfer_ids],
            session.get(Tee, tee_id),
            session.exec(select(Hole).where(Hole.tee_id == tee_id)).all(),
            tournament.date,
        )

    golfer = next(g for g in golfers if g.golfer == "Tournament Golfer")
    front = on_tee([league.tournament_golfer_id], league.ladies_tee_id)
    back = on_tee([league.tournament_golfer_id], league.mens_tee_id)
    assert front > 0 and back > 0
    assert (golfer.handicap_index, golfer.front_course_handicap) == (20.0, front)
    assert (golfer.back_course_handicap, golfer.tournament_course_handicap) == (
        back,
        front + back,
    )
    (team,) = teams
    both = [league.tournament_golfer_id, partner_id]
    assert team.tournament_team_handicap == (
        on_tee(both, league.ladies_tee_id) + on_tee(both, league.mens_tee_id)
    )


def test_compile_handicaps_logs_whole_messages(
    league: League, session: Session, log_messages: list[str]
):
    add_scramble_partner(league, session)
    golfers, teams = tournaments_service.compile_tournament_handicaps(
        session=session, tournament_id=league.tournament_id
    )

    golfer = golfers[0]
    (golfer_line,) = [
        m for m in log_messages if m.startswith(f"{golfer.team}: {golfer.golfer} (")
    ]
    assert "Front: " in golfer_line
    assert "Back: " in golfer_line
    assert golfer_line.endswith(
        f"Course Handicap = {golfer.tournament_course_handicap}"
    )

    (team,) = teams
    (team_line,) = [m for m in log_messages if m.startswith(f"{team.team}: front ")]
    assert team_line.endswith(f"-> {team.tournament_team_handicap}")


def test_compile_handicaps_logs_names_with_braces(league: League, session: Session):
    add_scramble_partner(league, session)
    team = session.get(Team, league.tournament_team_id)
    team.name = "Team {x}"
    session.add(team)
    session.commit()

    golfers, teams = tournaments_service.compile_tournament_handicaps(
        session=session, tournament_id=league.tournament_id
    )
    assert teams[0].team == "Team {x}"


def test_compile_handicaps_unknown_tournament(session: Session):
    with pytest.raises(NotFoundError, match="Cannot find tournament with id 99999"):
        tournaments_service.compile_tournament_handicaps(
            session=session, tournament_id=99999
        )


# --- Statistics (#382) ----------------------------------------------------------


def test_get_statistics(session: Session, league: League):
    stats = tournaments_service.get_statistics(session, league.tournament_id)
    (golfer,) = stats.golfers
    assert (golfer.golfer_id, golfer.golfer_team_id, golfer.num_holes) == (
        league.tournament_golfer_id,
        league.tournament_team_id,
        3,
    )
    assert golfer.gross_scoring.num_bogeys == 2


def test_get_statistics_without_rounds(session: Session):
    assert tournaments_service.get_statistics(session, 99999).golfers == []


def test_ids_come_from_the_url(league: League, session: Session):
    """#407: a create never names a record, and an update changes only the
    tournament in the URL."""
    data = TournamentCreate.model_validate(
        session.get(Tournament, league.tournament_id).model_dump()
    )
    with pytest.raises(ValidationError, match="A new tournament can't have an id"):
        tournaments_service.create_tournament(session, data)
    other = tournaments_service.create_tournament(
        session, data.model_copy(update={"id": None, "name": "Other"})
    )
    with pytest.raises(ValidationError, match="Tournament id doesn't match the URL"):
        tournaments_service.update_tournament(session, other.id, data)

    renamed = data.model_copy(update={"id": None, "name": "Renamed"})
    tournament = tournaments_service.update_tournament(
        session, league.tournament_id, renamed
    )
    assert (tournament.id, tournament.name) == (league.tournament_id, "Renamed")


@pytest.mark.parametrize("year", [2021, 2024])
def test_post_rounds_scores_with_handicap_system_for_date_played(
    league: League, session: Session, year: int
):
    set_playing_handicap(session, league.mens_tee_id, league.tournament_golfer_id, 2)
    data = rounds_input(session, league)
    data.date_played = datetime(year, 7, 1, tzinfo=timezone.utc)
    # The most strokes allowed: 2 x par + the one handicap stroke on each hole
    for hole_input in data.rounds[0].holes:
        hole_input.gross_score = 2 * session.get(Hole, hole_input.hole_id).par + 1

    (summary,) = tournaments_service.post_rounds(session, data)

    ahs = get_handicap_system_for_year(year)
    hole_results = session.exec(
        select(HoleResult).where(HoleResult.round_id == summary.round_id)
    ).all()
    assert len(hole_results) > 0
    for hole_result in hole_results:
        assert hole_result.adjusted_gross_score == (
            ahs.compute_hole_adjusted_gross_score(
                par=hole_result.hole.par,
                stroke_index=hole_result.hole.stroke_index,
                score=hole_result.gross_score,
                course_handicap=2,
            )
        )


# --- Server-computed playing handicaps and limits (#436, D4, D5) -----------------


def posted_playing_handicaps(session: Session, round_id: int) -> set[int]:
    links = session.exec(
        select(RoundGolferLink).where(RoundGolferLink.round_id == round_id)
    ).all()
    return {link.playing_handicap for link in links}


def test_post_rounds_computes_playing_handicap(league: League, session: Session):
    set_playing_handicap(session, league.mens_tee_id, league.tournament_golfer_id, 6)
    (summary,) = tournaments_service.post_rounds(session, rounds_input(session, league))

    assert posted_playing_handicaps(session, summary.round_id) == {6}


def test_post_rounds_without_index_plays_scratch(league: League, session: Session):
    data = rounds_input(session, league)

    (summary,) = tournaments_service.post_rounds(session, data)

    assert posted_playing_handicaps(session, summary.round_id) == {0}


def test_post_rounds_applies_shamble_allowance(league: League, session: Session):
    set_playing_handicap(session, league.mens_tee_id, league.tournament_golfer_id, 10)
    tournament = session.get(Tournament, league.tournament_id)
    tournament.shamble = True
    session.add(tournament)
    session.commit()

    (summary,) = tournaments_service.post_rounds(session, rounds_input(session, league))

    # Index 9.0 is a course handicap of 9.96 on the tee: 0.7 x 9.96 = 6.97
    assert posted_playing_handicaps(session, summary.round_id) == {7}


def test_post_rounds_scramble_team_handicap(league: League, session: Session):
    partner_id = add_golfer(session)
    set_playing_handicap(session, league.mens_tee_id, league.tournament_golfer_id, 20)
    set_playing_handicap(session, league.mens_tee_id, partner_id, 10)
    data = rounds_input(
        session, league, golfer_ids=[league.tournament_golfer_id, partner_id]
    )

    summaries = tournaments_service.post_rounds(session, data)

    # One round for both golfers, with the team handicap:
    # 0.25 x 10 + 0.20 x 10 + 0.15 x 20 + 0.10 x 20 = 9.5, half up
    assert {summary.round_id for summary in summaries} == {summaries[0].round_id}
    assert posted_playing_handicaps(session, summaries[0].round_id) == {10}


def test_post_rounds_rejects_more_than_four_golfers(league: League, session: Session):
    golfer_ids = [league.tournament_golfer_id] + [
        add_golfer(session, f"Partner {i}") for i in range(4)
    ]
    data = rounds_input(session, league, golfer_ids=golfer_ids)
    with pytest.raises(ValidationError, match="has 5 golfers; at most 4"):
        tournaments_service.post_rounds(session, data)


def test_post_rounds_rejects_scores_out_of_range(league: League, session: Session):
    data = rounds_input(session, league)  # no index: scratch, so 2 x par
    for hole_input in data.rounds[0].holes:
        if session.get(Hole, hole_input.hole_id).number == 2:  # par 3
            hole_input.gross_score = 7

    with pytest.raises(
        ValidationError,
        match=r"Invalid scores for Tournament Golfer: hole 2 \(7, allowed 1-6\)",
    ):
        tournaments_service.post_rounds(session, data)
    assert round_count(session) == 3  # the league fixture's rounds only


@pytest.mark.parametrize(
    "shamble, handicap, expected",
    [(False, 7, 7), (True, 10, 7), (None, 3, 3)],
)
def test_tournament_playing_handicap(
    league: League, session: Session, shamble, handicap, expected
):
    set_playing_handicap(
        session, league.mens_tee_id, league.tournament_golfer_id, handicap
    )
    tournament = session.get(Tournament, league.tournament_id)
    tournament.shamble = shamble
    tee = session.get(Tee, league.mens_tee_id)
    holes = session.exec(select(Hole).where(Hole.tee_id == tee.id)).all()

    assert (
        tournaments_service.tournament_playing_handicap(
            tournament,
            [session.get(Golfer, league.tournament_golfer_id)],
            tee,
            holes,
            datetime(2024, 7, 1, tzinfo=timezone.utc),
        )
        == expected
    )


def test_post_rounds_uses_playing_handicap_override(league: League, session: Session):
    set_playing_handicap(session, league.mens_tee_id, league.tournament_golfer_id, 6)
    data = rounds_input(session, league, playing_handicap_override=3)

    (summary,) = tournaments_service.post_rounds(session, data)

    assert posted_playing_handicaps(session, summary.round_id) == {3}


def test_post_rounds_adds_highlights(league: League, seasons, session: Session):
    """An eagle on the par 5 (hole 3) is highlighted for the tournament (#479)."""
    from app.models.highlight import Highlight, HighlightKind

    holes = sorted(
        session.exec(select(Hole).where(Hole.tee_id == league.mens_tee_id)).all(),
        key=lambda h: h.number,
    )
    scores = {1: 4, 2: 3, 3: 3}
    tournaments_service.post_rounds(
        session,
        rounds_input(
            session,
            league,
            holes=[
                HoleResultInput(hole_id=h.id, gross_score=scores[h.number])
                for h in holes
            ],
        ),
    )
    session.rollback()
    (eagle,) = session.exec(
        select(Highlight).where(Highlight.tournament_id == league.tournament_id)
    ).all()
    assert eagle.kind == HighlightKind.EAGLE
    assert eagle.team_id == league.tournament_team_id
