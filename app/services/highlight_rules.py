"""Which automatic highlights posted scores give (#479).

Pure functions over the facts the repository gathers, so the rules are tested
without a database. Each highlight gets a dedupe key that stays the same when
it's recalculated: a corrected score updates it (an eagle corrected to a
birdie removes it) instead of adding another.

- A hole in one on any hole; an albatross (3 or more under par) or an eagle
  (2 under) otherwise. A hole in one on a par 4 is a hole in one, not an
  albatross.
- The lowest gross and the lowest net round of each completed week of a
  flight: a week is complete once every match in it has rounds posted, or
  points set without rounds (a forfeit). Tied rounds each get a highlight.
- A team's run of 3 or more wins in a row, by match points: a tie or a loss
  ends it, a week without a match doesn't. A forfeit counts by its points.
- In a playoff flight (#487), a match won by a team seeded lower than its
  opponent (an upset), or else won by CLOSE_WIN_MARGIN points or fewer (a close
  win). Only matches with rounds posted count: a forfeit is neither, and a tie
  has no winner. A close upset is an upset.
- Every highlight from a playoff flight's last two weeks names its round in
  `details["round"]`: "Final" for the last week, "Semifinals" for the one
  before. Earlier rounds keep their week number.
"""

from collections import defaultdict

from app.models.highlight import (
    HighlightKind,
    MatchFacts,
    PlannedHighlight,
    RoundFacts,
)

STREAK_MIN_WINS = 3
# The dashboard mockup's margin for a close playoff win, in match points
CLOSE_WIN_MARGIN = 1.0


def hole_highlights(
    rounds: list[RoundFacts],
    *,
    year: int,
    flight_id: int | None = None,
    tournament_id: int | None = None,
) -> list[PlannedHighlight]:
    planned = []
    for round_ in rounds:
        for hole in round_.holes:
            if hole.gross_score < 1:
                continue
            if hole.gross_score == 1:
                kind = HighlightKind.HOLE_IN_ONE
            elif hole.gross_score <= hole.par - 3:
                kind = HighlightKind.ALBATROSS
            elif hole.gross_score == hole.par - 2:
                kind = HighlightKind.EAGLE
            else:
                continue
            planned.append(
                PlannedHighlight(
                    kind=kind,
                    year=year,
                    golfer_id=round_.golfer_id,
                    team_id=round_.team_id,
                    flight_id=flight_id,
                    tournament_id=tournament_id,
                    match_id=round_.match_id,
                    round_id=round_.round_id,
                    week=round_.week,
                    occurred_on=round_.played_on,
                    details={
                        "hole": hole.number,
                        "par": hole.par,
                        "gross_score": hole.gross_score,
                    },
                    dedupe_key=f"hole:round:{round_.round_id}:hole:{hole.number}",
                )
            )
    return planned


def completed_weeks(matches: list[MatchFacts]) -> set[int]:
    """Weeks in which every match has rounds, or points without rounds."""
    by_week: dict[int, list[MatchFacts]] = defaultdict(list)
    for match in matches:
        by_week[match.week].append(match)
    return {
        week
        for week, week_matches in by_week.items()
        if all(
            m.has_rounds or (m.home_score is not None and m.away_score is not None)
            for m in week_matches
        )
    }


def low_round_highlights(
    rounds: list[RoundFacts], matches: list[MatchFacts], *, year: int, flight_id: int
) -> list[PlannedHighlight]:
    weeks = completed_weeks(matches)
    by_week: dict[int, list[RoundFacts]] = defaultdict(list)
    for round_ in rounds:
        if round_.week in weeks:
            by_week[round_.week].append(round_)
    planned = []
    for week, week_rounds in sorted(by_week.items()):
        for kind, score in (
            (HighlightKind.LOW_GROSS_ROUND, "gross_score"),
            (HighlightKind.LOW_NET_ROUND, "net_score"),
        ):
            low = min(getattr(r, score) for r in week_rounds)
            tied = [r for r in week_rounds if getattr(r, score) == low]
            prefix = "low-gross" if kind == HighlightKind.LOW_GROSS_ROUND else "low-net"
            for round_ in tied:
                planned.append(
                    PlannedHighlight(
                        kind=kind,
                        year=year,
                        golfer_id=round_.golfer_id,
                        team_id=round_.team_id,
                        flight_id=flight_id,
                        match_id=round_.match_id,
                        round_id=round_.round_id,
                        week=week,
                        occurred_on=round_.played_on,
                        details={score: low, "par": round_.par, "tied": len(tied)},
                        dedupe_key=f"{prefix}:flight:{flight_id}:week:{week}:round:{round_.round_id}",
                    )
                )
    return planned


def streak_highlights(
    matches: list[MatchFacts], *, year: int, flight_id: int
) -> list[PlannedHighlight]:
    results: dict[int, list[tuple[MatchFacts, bool]]] = defaultdict(list)
    for match in sorted(matches, key=lambda m: (m.week, m.match_id)):
        if match.home_score is None or match.away_score is None:
            continue
        results[match.home_team_id].append((match, match.home_score > match.away_score))
        results[match.away_team_id].append((match, match.away_score > match.home_score))
    planned = []
    for team_id, team_results in results.items():
        run: list[MatchFacts] = []
        for match, won in [*team_results, (None, False)]:
            if won:
                run.append(match)
                continue
            # A run of forfeits alone has no date to show it on
            played_on = next((m.played_on for m in reversed(run) if m.played_on), None)
            if len(run) >= STREAK_MIN_WINS and played_on is not None:
                first, last = run[0], run[-1]
                planned.append(
                    PlannedHighlight(
                        kind=HighlightKind.WIN_STREAK,
                        year=year,
                        team_id=team_id,
                        flight_id=flight_id,
                        match_id=last.match_id,
                        week=last.week,
                        occurred_on=played_on,
                        details={
                            "wins": len(run),
                            "first_week": first.week,
                            "last_week": last.week,
                        },
                        dedupe_key=(
                            f"streak:flight:{flight_id}:team:{team_id}:from:{first.week}"
                        ),
                    )
                )
            run = []
    return planned


def playoff_highlights(
    matches: list[MatchFacts], *, year: int, flight_id: int
) -> list[PlannedHighlight]:
    planned = []
    for match in sorted(matches, key=lambda m: (m.week, m.match_id)):
        if (
            not match.has_rounds
            or match.played_on is None
            or match.home_score is None
            or match.away_score is None
            or match.home_score == match.away_score
        ):
            continue
        home = (
            match.home_team_id,
            match.home_team_name,
            match.home_score,
            match.home_seed,
        )
        away = (
            match.away_team_id,
            match.away_team_name,
            match.away_score,
            match.away_seed,
        )
        winner, loser = (
            (home, away) if match.home_score > match.away_score else (away, home)
        )
        winner_id, _, score, seed = winner
        opponent_id, opponent_name, opponent_score, opponent_seed = loser
        margin = score - opponent_score
        if seed is not None and opponent_seed is not None and seed > opponent_seed:
            kind = HighlightKind.UPSET
        elif margin <= CLOSE_WIN_MARGIN:
            kind = HighlightKind.CLOSE_WIN
        else:
            continue
        planned.append(
            PlannedHighlight(
                kind=kind,
                year=year,
                team_id=winner_id,
                flight_id=flight_id,
                match_id=match.match_id,
                week=match.week,
                occurred_on=match.played_on,
                details={
                    "score": score,
                    "opponent_score": opponent_score,
                    "margin": margin,
                    "seed": seed,
                    "opponent_seed": opponent_seed,
                    "opponent_team_id": opponent_id,
                    "opponent_name": opponent_name,
                },
                # One per match: a correction that changes the result updates it
                dedupe_key=f"playoff:match:{match.match_id}",
            )
        )
    return planned


def playoff_round(week: int | None, weeks: int) -> str | None:
    """The round a playoff week is, counted back from the last: only the final
    and the semifinals have names."""
    if week is None:
        return None
    if week == weeks:
        return "Final"
    if week == weeks - 1:
        return "Semifinals"
    return None


def flight_highlights(
    rounds: list[RoundFacts],
    matches: list[MatchFacts],
    *,
    year: int,
    flight_id: int,
    playoff_weeks: int | None = None,
) -> list[PlannedHighlight]:
    """`playoff_weeks` is a playoff flight's length; None for other flights."""
    planned = [
        *hole_highlights(rounds, year=year, flight_id=flight_id),
        *low_round_highlights(rounds, matches, year=year, flight_id=flight_id),
        *streak_highlights(matches, year=year, flight_id=flight_id),
    ]
    if playoff_weeks is None:
        return planned
    planned.extend(playoff_highlights(matches, year=year, flight_id=flight_id))
    for plan in planned:
        if name := playoff_round(plan.week, playoff_weeks):
            plan.details = {**plan.details, "round": name}
    return planned


def tournament_highlights(
    rounds: list[RoundFacts], *, year: int, tournament_id: int
) -> list[PlannedHighlight]:
    """Holes in one, albatrosses and eagles; tournaments have no weeks or streaks."""
    return hole_highlights(rounds, year=year, tournament_id=tournament_id)
