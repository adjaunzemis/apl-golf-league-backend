from sqlmodel import Session, desc, select

from app.models.flight import Flight
from app.models.golfer import Golfer
from app.models.highlight import Highlight, HighlightRead
from app.models.match import Match
from app.models.round import Round
from app.models.season import Season
from app.models.team import Team
from app.models.tournament import Tournament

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
