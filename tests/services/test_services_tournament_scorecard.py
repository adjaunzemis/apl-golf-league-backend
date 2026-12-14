"""Tournament team scorecards and previews (#436)."""

from datetime import datetime, timezone

import pytest
from sqlmodel import Session, select

from app.exceptions import NotFoundError, ValidationError
from app.models.golfer import Golfer, GolferAffiliation
from app.models.hole import Hole
from app.models.round import HoleResultInput, Round, RoundInput
from app.models.team_golfer_link import TeamGolferLink, TeamRole
from app.models.tournament import Tournament, TournamentInput
from app.services import tournaments as tournaments_service
from tests.league_fixture import League, set_playing_handicap

DATE_PLAYED = datetime(2024, 7, 1, tzinfo=timezone.utc)


def add_team_golfer(
    session: Session, league: League, name: str, division_id: int | None = None
) -> int:
    golfer = Golfer(name=name, affiliation=GolferAffiliation.APL_EMPLOYEE)
    session.add(golfer)
    session.flush()
    session.add(
        TeamGolferLink(
            team_id=league.tournament_team_id,
            golfer_id=golfer.id,
            division_id=division_id or league.tournament_division_id,
            role=TeamRole.PLAYER,
        )
    )
    session.commit()
    return golfer.id


def set_format(session: Session, league: League, **flags) -> None:
    tournament = session.get(Tournament, league.tournament_id)
    tournament.bestball = flags.get("bestball", 0)
    tournament.scramble = flags.get("scramble", False)
    tournament.locked = flags.get("locked", False)
    session.add(tournament)
    session.commit()


def preview_input(
    session: Session, league: League, scores: dict[int, list[int]]
) -> TournamentInput:
    """A round on the mens tee for each golfer, with gross scores for holes 1-3."""
    holes = sorted(
        session.exec(select(Hole).where(Hole.tee_id == league.mens_tee_id)).all(),
        key=lambda h: h.number,
    )
    return TournamentInput(
        tournament_id=league.tournament_id,
        date_played=DATE_PLAYED,
        rounds=[
            RoundInput(
                team_id=league.tournament_team_id,
                golfer_ids=[golfer_id],
                course_id=league.course_id,
                track_id=league.track_id,
                tee_id=league.mens_tee_id,
                holes=[
                    HoleResultInput(hole_id=h.id, gross_score=g)
                    for h, g in zip(holes, gross, strict=True)
                ],
            )
            for golfer_id, gross in scores.items()
        ],
    )


# --- Scorecard ------------------------------------------------------------------


def test_scorecard(league: League, session: Session):
    set_playing_handicap(session, league.ladies_tee_id, league.tournament_golfer_id, 4)

    card = tournaments_service.get_team_scorecard(
        session, league.tournament_id, league.tournament_team_id
    )

    assert (card.tournament_id, card.team_id) == (
        league.tournament_id,
        league.tournament_team_id,
    )
    # The division's primary (ladies) tee, then its secondary (mens) tee
    primary, secondary = card.rounds
    assert [r.tee_id for r in card.rounds] == [league.ladies_tee_id, league.mens_tee_id]
    assert primary.golfer_ids == [league.tournament_golfer_id]
    assert primary.golfer_names == ["Tournament Golfer"]
    assert primary.division_id == league.tournament_division_id
    assert (primary.course_id, primary.track_id) == (league.course_id, league.track_id)
    assert primary.playing_handicap == 4
    assert [h.handicap_strokes for h in primary.holes] == [1, 1, 1]
    assert [h.max_strokes for h in primary.holes] == [9, 7, 11]
    assert secondary.playing_handicap > 4  # rated 35.5 for 3 holes of par 12


def test_scorecard_without_index_plays_scratch(league: League, session: Session):
    card = tournaments_service.get_team_scorecard(
        session, league.tournament_id, league.tournament_team_id
    )
    assert {r.playing_handicap for r in card.rounds} == {0}
    assert [h.max_strokes for h in card.rounds[0].holes] == [8, 6, 10]


def test_scorecard_scramble(league: League, session: Session):
    partner_id = add_team_golfer(session, league, "Partner")
    set_playing_handicap(session, league.ladies_tee_id, league.tournament_golfer_id, 20)
    set_playing_handicap(session, league.ladies_tee_id, partner_id, 10)
    set_format(session, league, scramble=True)

    card = tournaments_service.get_team_scorecard(
        session, league.tournament_id, league.tournament_team_id
    )

    assert len(card.rounds) == 2  # one per tee for the whole team
    first = card.rounds[0]
    assert set(first.golfer_ids) == {league.tournament_golfer_id, partner_id}
    # 0.25 x 10 + 0.20 x 10 + 0.15 x 20 + 0.10 x 20 = 9.5, half up
    assert first.playing_handicap == 10


def test_scorecard_scramble_with_too_many_golfers(league: League, session: Session):
    for i in range(4):
        add_team_golfer(session, league, f"Partner {i}")
    set_format(session, league, scramble=True)
    with pytest.raises(ValidationError, match="has 5 golfers"):
        tournaments_service.get_team_scorecard(
            session, league.tournament_id, league.tournament_team_id
        )


def test_scorecard_skips_golfer_outside_tournament_divisions(
    league: League, session: Session
):
    add_team_golfer(session, league, "Flight Only", league.flight_division_id)

    card = tournaments_service.get_team_scorecard(
        session, league.tournament_id, league.tournament_team_id
    )

    assert {name for r in card.rounds for name in r.golfer_names} == {
        "Tournament Golfer"
    }


@pytest.mark.parametrize("missing", ["tournament", "team", "flight team"])
def test_scorecard_not_found(league: League, session: Session, missing):
    tournament_id = 99999 if missing == "tournament" else league.tournament_id
    team_id = {
        "tournament": league.tournament_team_id,
        "team": 99999,
        "flight team": league.home_team_id,
    }[missing]
    with pytest.raises(NotFoundError):
        tournaments_service.get_team_scorecard(session, tournament_id, team_id)


# --- Preview --------------------------------------------------------------------


@pytest.fixture()
def three_golfers(league: League, session: Session) -> list[int]:
    """The tournament golfer and two partners, all scratch."""
    return [
        league.tournament_golfer_id,
        add_team_golfer(session, league, "Second"),
        add_team_golfer(session, league, "Third"),
    ]


@pytest.mark.parametrize(
    "flags, par, gross, net",
    [
        # Holes 1-3: scores (5, 4, 6), (4, 3, 4), (6, 5, 5)
        ({"bestball": 2}, 24, (9 + 7 + 10), (9 + 7 + 10)),
        ({"bestball": 1}, 12, (4 + 3 + 5), (4 + 3 + 5)),
        ({}, 12, (15 + 11 + 16), (15 + 11 + 16)),  # every score counts
    ],
)
def test_preview_team_round(
    league: League, session: Session, three_golfers, flags, par, gross, net
):
    set_format(session, league, **flags)
    first, second, third = three_golfers
    data = preview_input(
        session, league, {first: [5, 4, 6], second: [4, 3, 5], third: [6, 4, 5]}
    )

    preview = tournaments_service.preview_rounds(session, league.tournament_id, data)

    assert preview.is_valid
    assert [r.playing_handicap for r in preview.rounds] == [0, 0, 0]
    (team,) = preview.team_rounds
    assert (team.team_id, team.track_id) == (league.tournament_team_id, league.track_id)
    assert (team.par, team.gross_score, team.net_score) == (par, gross, net)


def test_preview_partly_entered(league: League, session: Session, three_golfers):
    set_format(session, league, bestball=2)
    first, second, third = three_golfers
    data = preview_input(
        session, league, {first: [5, 0, 6], second: [4, 3, 5], third: [6, 4, 0]}
    )

    preview = tournaments_service.preview_rounds(session, league.tournament_id, data)

    assert not preview.is_valid
    (team,) = preview.team_rounds
    assert [h.gross_score for h in team.holes] == [9, None, None]
    assert team.gross_score is None
    assert [h.is_valid for h in preview.rounds[0].holes] == [True, False, True]


def test_preview_scramble(league: League, session: Session, three_golfers):
    set_format(session, league, scramble=True)
    data = preview_input(session, league, {three_golfers[0]: [4, 3, 4]})
    data.rounds[0].golfer_ids = three_golfers

    preview = tournaments_service.preview_rounds(session, league.tournament_id, data)

    (team,) = preview.team_rounds
    assert (team.par, team.gross_score) == (12, 11)
    assert preview.rounds[0].golfer_ids == three_golfers


def test_preview_saves_nothing_and_ignores_lock(
    league: League, session: Session, three_golfers
):
    set_format(session, league, bestball=1, locked=True)
    rounds_before = len(session.exec(select(Round)).all())
    data = preview_input(session, league, {three_golfers[1]: [4, 4, 4]})

    tournaments_service.preview_rounds(session, league.tournament_id, data)

    session.rollback()
    assert len(session.exec(select(Round)).all()) == rounds_before


def test_preview_rejected(league: League, session: Session):
    data = preview_input(session, league, {league.tournament_golfer_id: [4, 4, 4]})
    with pytest.raises(ValidationError, match="is not for tournament"):
        tournaments_service.preview_rounds(session, 99999, data)
    data.tournament_id = 99999
    with pytest.raises(NotFoundError, match=r"Tournament \(id=99999\) not found"):
        tournaments_service.preview_rounds(session, 99999, data)


def test_team_rounds_counts_a_scramble_round_once(
    league: League, session: Session, three_golfers
):
    set_format(session, league, scramble=True)
    data = preview_input(session, league, {three_golfers[1]: [4, 3, 4]})
    data.rounds[0].golfer_ids = three_golfers[1:]
    tournaments_service.post_rounds(session, data)

    team_rounds = tournaments_service.get_team_rounds(
        session, league.tournament_id, league.tournament_team_id
    )

    # The fixture golfer's round (5, 4, 5) and the scramble round on the same
    # track: the best of the two on each hole
    (team,) = team_rounds
    assert [h.gross_score for h in team.holes] == [4, 3, 4]


def test_team_rounds_not_found(league: League, session: Session):
    with pytest.raises(NotFoundError):
        tournaments_service.get_team_rounds(session, 99999, league.tournament_team_id)
    with pytest.raises(NotFoundError):
        tournaments_service.get_team_rounds(
            session, league.tournament_id, league.home_team_id
        )
