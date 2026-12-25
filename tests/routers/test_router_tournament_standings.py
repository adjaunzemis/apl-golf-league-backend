"""Tournament standings for each format, before the team scoring moves out of
the repository (#436)."""

from datetime import datetime, timezone

import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.models.golfer import Golfer, GolferAffiliation
from app.models.hole import Hole
from app.models.round import HoleResultInput, RoundInput
from app.models.team_golfer_link import TeamGolferLink, TeamRole
from app.models.tournament import Tournament, TournamentInput
from app.services import tournaments as tournaments_service
from tests.league_fixture import League, set_playing_handicap


@pytest.fixture()
def team_rounds(league: League, session: Session) -> dict[str, int]:
    """Three golfers on the tournament team, on holes 1-3 (pars 4, 3, 5):
    - the fixture's golfer: gross 5, 4, 5 and no strokes (net 5, 4, 5)
    - Low: gross 4, 4, 4, playing handicap 0 (net 4, 4, 4)
    - High: gross 6, 3, 6, playing handicap 9, a stroke on each hole (net 5, 2, 5)
    The server computes the playing handicaps from the golfers' indexes (D4).
    """
    holes = session.exec(select(Hole).where(Hole.tee_id == league.mens_tee_id)).all()
    golfer_ids = {}
    rounds = []
    for name, scores, playing_handicap in (
        ("Low", {1: 4, 2: 4, 3: 4}, 0),
        ("High", {1: 6, 2: 3, 3: 6}, 9),
    ):
        golfer = Golfer(name=name, affiliation=GolferAffiliation.APL_EMPLOYEE)
        session.add(golfer)
        session.flush()
        set_playing_handicap(session, league.mens_tee_id, golfer.id, playing_handicap)
        session.add(
            TeamGolferLink(
                team_id=league.tournament_team_id,
                golfer_id=golfer.id,
                division_id=league.tournament_division_id,
                role=TeamRole.PLAYER,
            )
        )
        golfer_ids[name] = golfer.id
        rounds.append(
            RoundInput(
                team_id=league.tournament_team_id,
                golfer_ids=[golfer.id],
                golfer_playing_handicap=playing_handicap,
                course_id=league.course_id,
                track_id=league.track_id,
                tee_id=league.mens_tee_id,
                holes=[
                    HoleResultInput(hole_id=h.id, gross_score=scores[h.number])
                    for h in holes
                ],
            )
        )
    session.commit()
    tournaments_service.post_rounds(
        session,
        TournamentInput(
            tournament_id=league.tournament_id,
            date_played=datetime(2024, 7, 1, tzinfo=timezone.utc),
            rounds=rounds,
        ),
    )
    golfer_ids["Tournament Golfer"] = league.tournament_golfer_id
    return golfer_ids


def set_format(session: Session, league: League, **flags) -> None:
    tournament = session.get(Tournament, league.tournament_id)
    for flag in ("bestball", "scramble", "individual"):
        setattr(tournament, flag, flags.get(flag, 0 if flag == "bestball" else False))
    session.add(tournament)
    session.commit()


def standings(client: TestClient, league: League) -> dict:
    response = client.get(f"/tournaments/standings/{league.tournament_id}")
    assert response.status_code == status.HTTP_200_OK
    return response.json()


@pytest.mark.parametrize(
    "flags, gross, net",
    [
        # The lowest score on each hole: gross 4 + 3 + 4, net 4 + 2 + 4
        ({"bestball": 1}, 11, 10),
        # The two lowest: gross (4+5) + (3+4) + (4+5), net (4+5) + (2+4) + (4+5)
        ({"bestball": 2}, 25, 24),
        # Fewer golfers than balls: every score counts
        ({"bestball": 4}, 41, 38),
        # A scramble counts the lowest score on each hole
        ({"scramble": True}, 11, 10),
    ],
)
def test_team_standings(
    league: League,
    session: Session,
    client_unauthorized: TestClient,
    team_rounds,
    flags,
    gross,
    net,
):
    set_format(session, league, **flags)

    data = standings(client_unauthorized, league)

    (team,) = data["teams"]
    assert team["team_id"] == league.tournament_team_id
    assert (team["gross_score"], team["net_score"]) == (gross, net)
    assert data["golfers"] == []


def test_individual_standings(
    league: League, session: Session, client_unauthorized: TestClient, team_rounds
):
    set_format(session, league, individual=True)

    data = standings(client_unauthorized, league)

    assert data["teams"] == []
    by_name = {g["golfer_name"]: g for g in data["golfers"]}
    assert {
        name: (g["golfer_playing_handicap"], g["gross_score"], g["net_score"])
        for name, g in by_name.items()
    } == {
        "Tournament Golfer": (12, 14, 14),
        "Low": (0, 12, 12),
        "High": (9, 15, 12),
    }
    assert by_name["Low"]["golfer_id"] == team_rounds["Low"]


def test_standings_without_format(
    league: League, session: Session, client_unauthorized: TestClient, team_rounds
):
    set_format(session, league)
    assert standings(client_unauthorized, league) == {
        "tournament_id": league.tournament_id,
        "teams": [],
        "golfers": [],
    }


@pytest.mark.parametrize(
    "flags, par, gross, net",
    [
        ({"bestball": 1}, 12, 11, 10),
        ({"bestball": 2}, 24, 25, 24),
        ({"scramble": True}, 12, 11, 10),
        ({}, 12, 41, 38),  # every score counts (the standings list no teams)
    ],
)
def test_read_team_rounds(
    league: League,
    session: Session,
    client_unauthorized: TestClient,
    team_rounds,
    flags,
    par,
    gross,
    net,
):
    set_format(session, league, **flags)

    response = client_unauthorized.get(
        f"/tournaments/{league.tournament_id}/teams/{league.tournament_team_id}/team-rounds"
    )

    assert response.status_code == status.HTTP_200_OK
    (team,) = response.json()
    assert (team["team_id"], team["track_id"]) == (
        league.tournament_team_id,
        league.track_id,
    )
    assert (team["par"], team["gross_score"], team["net_score"]) == (par, gross, net)
    assert len(team["holes"]) == 3


def test_read_team_rounds_team_not_in_tournament(
    league: League, session: Session, client_unauthorized: TestClient
):
    team_id = league.tournament_team_id
    # The fixture's round is the team's only one
    assert tournaments_service.get_team_rounds(session, league.tournament_id, team_id)
    response = client_unauthorized.get(
        f"/tournaments/{league.tournament_id}/teams/{league.home_team_id}/team-rounds"
    )
    assert response.status_code == status.HTTP_404_NOT_FOUND
