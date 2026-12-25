"""Highlights for the tests: one of each source in the league fixture's flight."""

from datetime import date, datetime, timezone

import pytest
from sqlmodel import Session

from app.models.highlight import Highlight, HighlightKind, HighlightSource
from app.models.season import Season
from tests.league_fixture import League

NOW = datetime(2024, 6, 10, 20, tzinfo=timezone.utc)


def make_highlight(league: League, **values) -> Highlight:
    defaults = dict(
        year=2024,
        flight_id=league.flight_id,
        golfer_id=league.home_golfer_id,
        team_id=league.home_team_id,
        match_id=league.match_id,
        round_id=league.home_round_id,
        week=1,
        kind=HighlightKind.EAGLE,
        source=HighlightSource.AUTO,
        occurred_on=date(2024, 6, 10),
        details={"hole": 3, "gross_score": 2, "par": 4},
        dedupe_key=f"eagle:round:{league.home_round_id}:hole:3",
        created_at=NOW,
        updated_at=NOW,
    )
    return Highlight(**{**defaults, **values})


@pytest.fixture()
def seasons(session: Session) -> None:
    session.add_all([Season(year=2023), Season(year=2024, is_active=True)])
    session.commit()


@pytest.fixture()
def highlights(league: League, seasons, session: Session) -> dict[str, Highlight]:
    """An automatic eagle and an officer's kudos in the flight, and a league-wide kudos."""
    eagle = make_highlight(league)
    kudos = make_highlight(
        league,
        kind=HighlightKind.KUDOS,
        source=HighlightSource.MANUAL,
        message="Thanks for running the beer cart",
        details={},
        dedupe_key=None,
        match_id=None,
        round_id=None,
        occurred_on=date(2024, 6, 12),
    )
    league_wide = make_highlight(
        league,
        kind=HighlightKind.KUDOS,
        source=HighlightSource.MANUAL,
        message="Thanks to everyone who came out in the rain",
        details={},
        dedupe_key=None,
        flight_id=None,
        golfer_id=None,
        team_id=None,
        match_id=None,
        round_id=None,
        week=None,
        occurred_on=date(2024, 6, 1),
    )
    session.add_all([eagle, kudos, league_wide])
    session.commit()
    return {"eagle": eagle, "kudos": kudos, "league_wide": league_wide}
