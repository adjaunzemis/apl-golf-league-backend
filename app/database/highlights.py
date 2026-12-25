from collections import defaultdict
from datetime import date, datetime, timezone

from sqlalchemy import func
from sqlalchemy.orm import aliased
from sqlmodel import Session, desc, select

from app.models.flight import Flight
from app.models.flight_team_link import FlightTeamLink
from app.models.golfer import Golfer
from app.models.highlight import (
    Highlight,
    HighlightRead,
    HighlightSource,
    HoleFacts,
    MatchFacts,
    RoundFacts,
)
from app.models.hole import Hole
from app.models.hole_result import HoleResult
from app.models.match import Match
from app.models.match_round_link import MatchRoundLink
from app.models.round import Round
from app.models.round_golfer_link import RoundGolferLink
from app.models.season import Season
from app.models.team import Team
from app.models.team_golfer_link import TeamGolferLink
from app.models.tournament import Tournament
from app.models.tournament_round_link import TournamentRoundLink
from app.models.tournament_team_link import TournamentTeamLink
from app.utilities.dates import LEAGUE_TIMEZONE

# The records a highlight can point at, by its column
REFERENCES: dict[str, type] = {
    "golfer_id": Golfer,
    "team_id": Team,
    "flight_id": Flight,
    "tournament_id": Tournament,
    "match_id": Match,
    "round_id": Round,
}


def _read_query():
    return (
        select(
            Highlight,
            Golfer.name,
            Team.name,
            Flight.name,
            Tournament.name,
        )
        .outerjoin(Golfer, Golfer.id == Highlight.golfer_id)
        .outerjoin(Team, Team.id == Highlight.team_id)
        .outerjoin(Flight, Flight.id == Highlight.flight_id)
        .outerjoin(Tournament, Tournament.id == Highlight.tournament_id)
    )


def _to_read(row) -> HighlightRead:
    highlight, golfer_name, team_name, flight_name, tournament_name = row
    return HighlightRead.model_validate(
        highlight,
        update={
            "golfer_name": golfer_name,
            "team_name": team_name,
            "flight_name": flight_name,
            "tournament_name": tournament_name,
        },
    )


def get_highlight(session: Session, highlight_id: int) -> Highlight | None:
    return session.get(Highlight, highlight_id)


def get_highlight_read(session: Session, highlight_id: int) -> HighlightRead | None:
    row = session.exec(_read_query().where(Highlight.id == highlight_id)).first()
    return _to_read(row) if row else None


def get_highlights(
    session: Session,
    *,
    year: int | None = None,
    golfer_id: int | None = None,
    team_id: int | None = None,
    flight_id: int | None = None,
    tournament_id: int | None = None,
    include_hidden: bool = False,
    limit: int | None = None,
) -> list[HighlightRead]:
    """Highlights matching every filter given, newest first."""
    query = _read_query()
    for column, value in (
        (Highlight.year, year),
        (Highlight.golfer_id, golfer_id),
        (Highlight.team_id, team_id),
        (Highlight.flight_id, flight_id),
        (Highlight.tournament_id, tournament_id),
    ):
        if value is not None:
            query = query.where(column == value)
    if not include_hidden:
        query = query.where(Highlight.hidden == False)  # noqa: E712
    query = query.order_by(desc(Highlight.occurred_on), desc(Highlight.id))
    if limit is not None:
        query = query.limit(limit)
    return [_to_read(row) for row in session.exec(query).all()]


def season_exists(session: Session, year: int) -> bool:
    return session.get(Season, year) is not None


def missing_references(
    session: Session, references: dict[str, int | None]
) -> list[str]:
    """The given references (column: id) whose record doesn't exist, as
    "Golfer (id=5)"."""
    missing = []
    for column, record_id in references.items():
        if record_id is not None and session.get(REFERENCES[column], record_id) is None:
            missing.append(f"{REFERENCES[column].__name__} (id={record_id})")
    return missing


def get_flight_year(session: Session, flight_id: int) -> int | None:
    flight = session.get(Flight, flight_id)
    return flight.year if flight else None


def get_playoff_weeks(session: Session, flight_id: int) -> int | None:
    """A playoff flight's number of weeks; None for any other flight."""
    flight = session.get(Flight, flight_id)
    return flight.weeks if flight and flight.is_playoff else None


def get_tournament_year(session: Session, tournament_id: int) -> int | None:
    tournament = session.get(Tournament, tournament_id)
    return tournament.year if tournament else None


def add_highlight(session: Session, highlight: Highlight) -> Highlight:
    session.add(highlight)
    session.flush()
    session.refresh(highlight)
    return highlight


def delete_highlight(session: Session, highlight: Highlight) -> None:
    session.delete(highlight)
    session.flush()


# Automatic highlights (#479)


def _league_date(value: datetime) -> date:
    """The day a round was played, in the league's time zone (SQLite returns
    naive UTC timestamps)."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(LEAGUE_TIMEZONE).date()


def _round_facts(rows) -> tuple[list[RoundFacts], dict[int, set[int]]]:
    """Rows of (round id, date, golfer id, hole number, par, gross, net, match
    id, week) into one RoundFacts per round, without its team, and each round's
    golfers. A round with one golfer is theirs; a group round has none."""
    golfers: dict[int, set[int]] = defaultdict(set)
    holes: dict[int, dict[int, tuple[int, int, int]]] = defaultdict(dict)
    info: dict[int, tuple[datetime, int | None, int | None]] = {}
    for round_id, played, golfer_id, number, par, gross, net, match_id, week in rows:
        if golfer_id is not None:
            golfers[round_id].add(golfer_id)
        holes[round_id][number] = (par, gross, net)
        info[round_id] = (played, match_id, week)
    facts = []
    for round_id, (played, match_id, week) in sorted(info.items()):
        round_golfers = golfers[round_id]
        round_holes = holes[round_id]
        facts.append(
            RoundFacts(
                round_id=round_id,
                played_on=_league_date(played),
                golfer_id=next(iter(round_golfers))
                if len(round_golfers) == 1
                else None,
                team_id=None,
                match_id=match_id,
                week=week,
                gross_score=sum(g for _, g, _ in round_holes.values()),
                net_score=sum(n for _, _, n in round_holes.values()),
                par=sum(p for p, _, _ in round_holes.values()),
                holes=[
                    HoleFacts(number=number, par=par, gross_score=gross)
                    for number, (par, gross, _) in sorted(round_holes.items())
                ],
            )
        )
    return facts, golfers


def get_flight_round_facts(session: Session, flight_id: int) -> list[RoundFacts]:
    """The flight's posted match rounds, with their holes, in one query."""
    rows = session.exec(
        select(
            Round.id,
            Round.date_played,
            RoundGolferLink.golfer_id,
            Hole.number,
            Hole.par,
            HoleResult.gross_score,
            HoleResult.net_score,
            Match.id,
            Match.week,
            MatchRoundLink.team_id,
        )
        .join(MatchRoundLink, MatchRoundLink.match_id == Match.id)
        .join(Round, Round.id == MatchRoundLink.round_id)
        .join(HoleResult, HoleResult.round_id == Round.id)
        .join(Hole, Hole.id == HoleResult.hole_id)
        .outerjoin(RoundGolferLink, RoundGolferLink.round_id == Round.id)
        .where(Match.flight_id == flight_id)
    ).all()
    facts, _ = _round_facts([row[:9] for row in rows])
    teams = {row[0]: row[9] for row in rows}
    for fact in facts:
        fact.team_id = teams[fact.round_id]
    return facts


def get_flight_match_facts(session: Session, flight_id: int) -> list[MatchFacts]:
    posted = (
        select(
            MatchRoundLink.match_id.label("match_id"),
            func.min(Round.date_played).label("played"),
        )
        .join(Round, Round.id == MatchRoundLink.round_id)
        .group_by(MatchRoundLink.match_id)
        .subquery()
    )
    home_team, away_team = aliased(Team), aliased(Team)
    home_link, away_link = aliased(FlightTeamLink), aliased(FlightTeamLink)
    rows = session.exec(
        select(
            Match,
            posted.c.played,
            home_team.name,
            away_team.name,
            home_link.seed,
            away_link.seed,
        )
        .outerjoin(posted, posted.c.match_id == Match.id)
        .join(home_team, home_team.id == Match.home_team_id)
        .join(away_team, away_team.id == Match.away_team_id)
        .outerjoin(
            home_link,
            (home_link.flight_id == Match.flight_id)
            & (home_link.team_id == Match.home_team_id),
        )
        .outerjoin(
            away_link,
            (away_link.flight_id == Match.flight_id)
            & (away_link.team_id == Match.away_team_id),
        )
        .where(Match.flight_id == flight_id)
    ).all()
    return [
        MatchFacts(
            match_id=match.id,
            week=match.week,
            home_team_id=match.home_team_id,
            away_team_id=match.away_team_id,
            home_score=match.home_score,
            away_score=match.away_score,
            has_rounds=played is not None,
            played_on=_league_date(played) if played is not None else None,
            home_team_name=home_name,
            away_team_name=away_name,
            home_seed=home_seed,
            away_seed=away_seed,
        )
        for match, played, home_name, away_name, home_seed, away_seed in rows
    ]


def get_tournament_round_facts(
    session: Session, tournament_id: int
) -> list[RoundFacts]:
    """The tournament's rounds, with their holes; a golfer's team is their
    team in the tournament."""
    rows = session.exec(
        select(
            Round.id,
            Round.date_played,
            RoundGolferLink.golfer_id,
            Hole.number,
            Hole.par,
            HoleResult.gross_score,
            HoleResult.net_score,
        )
        .join(TournamentRoundLink, TournamentRoundLink.round_id == Round.id)
        .join(HoleResult, HoleResult.round_id == Round.id)
        .join(Hole, Hole.id == HoleResult.hole_id)
        .outerjoin(RoundGolferLink, RoundGolferLink.round_id == Round.id)
        .where(TournamentRoundLink.tournament_id == tournament_id)
    ).all()
    team_rows = session.exec(
        select(TeamGolferLink.golfer_id, TeamGolferLink.team_id)
        .join(TournamentTeamLink, TournamentTeamLink.team_id == TeamGolferLink.team_id)
        .where(TournamentTeamLink.tournament_id == tournament_id)
    ).all()
    teams = {golfer_id: team_id for golfer_id, team_id in team_rows}
    facts, golfers = _round_facts([(*row, None, None) for row in rows])
    # A group round is its team's: the team of any of its golfers
    for fact in facts:
        fact.team_id = next(
            (teams[g] for g in sorted(golfers[fact.round_id]) if g in teams), None
        )
    return facts


def get_auto_highlights(
    session: Session, *, flight_id: int | None = None, tournament_id: int | None = None
) -> list[Highlight]:
    """The automatic highlights in a flight or a tournament."""
    query = select(Highlight).where(Highlight.source == HighlightSource.AUTO)
    if flight_id is not None:
        query = query.where(Highlight.flight_id == flight_id)
    if tournament_id is not None:
        query = query.where(Highlight.tournament_id == tournament_id)
    return list(session.exec(query).all())


def get_round_scopes(session: Session, round_id: int) -> tuple[list[int], list[int]]:
    """The flights (through its match) and tournaments a round is in."""
    flight_ids = session.exec(
        select(Match.flight_id)
        .join(MatchRoundLink, MatchRoundLink.match_id == Match.id)
        .where(MatchRoundLink.round_id == round_id)
    ).all()
    tournament_ids = session.exec(
        select(TournamentRoundLink.tournament_id).where(
            TournamentRoundLink.round_id == round_id
        )
    ).all()
    return sorted(set(flight_ids)), sorted(set(tournament_ids))


def get_flight_ids(session: Session, year: int) -> list[int]:
    return list(session.exec(select(Flight.id).where(Flight.year == year)).all())


def get_tournament_ids(session: Session, year: int) -> list[int]:
    return list(
        session.exec(select(Tournament.id).where(Tournament.year == year)).all()
    )
