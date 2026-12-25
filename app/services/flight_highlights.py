"""Flight highlights: eagles, low rounds and winning streaks (#479).

Calculated from posted scores on each request, so correcting a score corrects
the highlights.
"""

from datetime import datetime

from sqlmodel import Session

from app.database import flights as db_flights
from app.database import rounds as db_rounds
from app.models.flight import FlightHighlight, FlightHighlights, FlightHighlightType
from app.models.hole_result import HoleResultData
from app.models.match import MatchSummary

MIN_STREAK = 3

_TYPE_ORDER = {kind: order for order, kind in enumerate(FlightHighlightType)}


def get_highlights(
    session: Session, flight_id: int, limit: int = 10
) -> FlightHighlights:
    """The flight's most recent highlights: newest week first, then by type.

    - Every hole in one, albatross and eagle, as soon as the round is posted
    - The lowest gross and net rounds of each completed week. Tied golfers each
      get a highlight
    - Each team's runs of three or more wins, in the week of the latest win
    """
    matches = db_flights.get_match_summaries(session=session, flight_id=flight_id)
    team_names = {m.home_team_id: m.home_team_name for m in matches}
    team_names |= {m.away_team_id: m.away_team_name for m in matches}

    match_rounds = db_flights.get_match_rounds(session, flight_id)
    holes = db_rounds.get_hole_results_by_round(
        session, [rnd.id for _, rnd, _, _ in match_rounds]
    )

    highlights: list[FlightHighlight] = []
    gross_rounds: dict[int, list[FlightHighlight]] = {}
    net_rounds: dict[int, list[FlightHighlight]] = {}
    match_dates: dict[int, datetime] = {}
    for match, rnd, golfer, team_link in match_rounds:
        match_dates[match.id] = rnd.date_played
        round_holes = holes.get(rnd.id, [])
        if not round_holes:
            continue

        base = {
            "week": match.week,
            "date_played": rnd.date_played,
            "team_id": team_link.team_id,
            "team_name": team_names[team_link.team_id],
            "golfer_id": golfer.id,
            "golfer_name": golfer.name,
            "match_id": match.id,
            "round_id": rnd.id,
        }
        for hole in round_holes:
            kind = classify_hole(hole)
            if kind is not None:
                highlights.append(
                    FlightHighlight(
                        type=kind,
                        hole_number=hole.number,
                        par=hole.par,
                        value=hole.gross_score,
                        **base,
                    )
                )
        gross_rounds.setdefault(match.week, []).append(
            FlightHighlight(
                type=FlightHighlightType.LOW_GROSS,
                value=sum(hole.gross_score for hole in round_holes),
                **base,
            )
        )
        net_rounds.setdefault(match.week, []).append(
            FlightHighlight(
                type=FlightHighlightType.LOW_NET,
                value=sum(hole.net_score for hole in round_holes),
                **base,
            )
        )

    completed = find_completed_weeks(matches)
    for rounds_by_week in (gross_rounds, net_rounds):
        for week, rounds in rounds_by_week.items():
            if week in completed:
                lowest = min(rnd.value for rnd in rounds)
                highlights.extend(rnd for rnd in rounds if rnd.value == lowest)

    highlights.extend(find_win_streaks(matches, match_dates))

    highlights.sort(
        key=lambda h: (-h.week, _TYPE_ORDER[h.type], h.golfer_name or h.team_name)
    )
    return FlightHighlights(flight_id=flight_id, highlights=highlights[:limit])


def classify_hole(hole: HoleResultData) -> FlightHighlightType | None:
    """The highlight for a hole's gross score, if it's two or more under par or
    a hole in one."""
    if hole.gross_score == 1:
        return FlightHighlightType.HOLE_IN_ONE
    if hole.gross_score <= hole.par - 3:
        return FlightHighlightType.ALBATROSS
    if hole.gross_score == hole.par - 2:
        return FlightHighlightType.EAGLE
    return None


def find_completed_weeks(matches: list[MatchSummary]) -> set[int]:
    """Weeks whose matches all have a score, forfeits included."""
    unfinished = {m.week for m in matches if not is_scored(m)}
    return {m.week for m in matches} - unfinished


def find_win_streaks(
    matches: list[MatchSummary], match_dates: dict[int, datetime]
) -> list[FlightHighlight]:
    """One highlight for each run of `MIN_STREAK` or more wins by a team. A tie
    or a loss ends a run; a bye or a match not played yet doesn't. A match won
    by forfeit counts, and has no date."""
    streaks: list[FlightHighlight] = []
    current: dict[int, FlightHighlight] = {}
    for match in sorted(matches, key=lambda m: m.week):
        if not is_scored(match):
            continue
        for team_id, team_name, points, opponent_points in (
            (
                match.home_team_id,
                match.home_team_name,
                match.home_score,
                match.away_score,
            ),
            (
                match.away_team_id,
                match.away_team_name,
                match.away_score,
                match.home_score,
            ),
        ):
            if points <= opponent_points:
                current.pop(team_id, None)
                continue
            previous = current.get(team_id)
            streak = FlightHighlight(
                type=FlightHighlightType.WIN_STREAK,
                week=match.week,
                date_played=match_dates.get(match.match_id),
                team_id=team_id,
                team_name=team_name,
                match_id=match.match_id,
                value=previous.value + 1 if previous else 1,
            )
            if streak.value > MIN_STREAK:
                streaks.remove(previous)  # replaced by the longer run
            if streak.value >= MIN_STREAK:
                streaks.append(streak)
            current[team_id] = streak
    return streaks


def is_scored(match: MatchSummary) -> bool:
    return match.home_score is not None and match.away_score is not None
