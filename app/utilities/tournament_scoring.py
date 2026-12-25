"""Tournament team and individual scores (#436): pure rules, no database."""

from app.models.round import RoundResults, RoundValidationResponse
from app.models.tournament import TournamentTeamHole, TournamentTeamRound


def best_ball_scores(rounds: list[RoundResults], num_balls: int = 1) -> tuple[int, int]:
    """A team's gross and net: on each hole (by number), the sum of its
    `num_balls` lowest scores, or of every score if fewer golfers played it.
    Gross and net are picked separately. A scramble is best-1: one score per
    hole."""
    gross_score = 0
    net_score = 0
    for hole_num in sorted({h.number for r in rounds for h in r.holes}):
        hole_gross_scores = [
            h.gross_score for r in rounds for h in r.holes if h.number == hole_num
        ]
        gross_score += sum(sorted(hole_gross_scores)[:num_balls])
        hole_net_scores = [
            h.net_score for r in rounds for h in r.holes if h.number == hole_num
        ]
        net_score += sum(sorted(hole_net_scores)[:num_balls])
    return gross_score, net_score


def individual_scores(rounds: list[RoundResults]) -> tuple[int, int]:
    """A golfer's total gross and net over their rounds."""
    return sum(r.gross_score for r in rounds), sum(r.net_score for r in rounds)


def team_round(
    team_id: int,
    track_id: int,
    rounds: list[RoundValidationResponse] | list[RoundResults],
    num_balls: int | None,
    par_multiplier: int = 1,
) -> TournamentTeamRound:
    """A team's round on one track from its golfers' (or its scramble's)
    rounds, entered (a preview) or posted: on each hole the sum of the `num_balls` lowest scores (all of
    them for None), gross and net picked separately. A hole has no score
    until every round has one (a gross score of 0 is not yet entered)."""
    holes = []
    for number in sorted({h.number for r in rounds for h in r.holes}):
        scores = [h for r in rounds for h in r.holes if h.number == number]
        par = scores[0].par * par_multiplier
        if len(scores) < len(rounds) or any(h.gross_score <= 0 for h in scores):
            holes.append(TournamentTeamHole(number=number, par=par))
            continue
        counted = len(scores) if num_balls is None else num_balls
        holes.append(
            TournamentTeamHole(
                number=number,
                par=par,
                gross_score=sum(sorted(h.gross_score for h in scores)[:counted]),
                net_score=sum(sorted(h.net_score for h in scores)[:counted]),
            )
        )
    complete = bool(holes) and all(h.gross_score is not None for h in holes)
    scored = [h for h in holes if h.gross_score is not None]
    return TournamentTeamRound(
        team_id=team_id,
        track_id=track_id,
        par=sum(h.par for h in holes),
        holes=holes,
        gross_score=sum(h.gross_score for h in holes) if complete else None,
        net_score=sum(h.net_score for h in holes) if complete else None,
        holes_complete=[h.number for h in scored],
        par_so_far=sum(h.par for h in scored),
        gross_score_so_far=sum(h.gross_score for h in scored),
        net_score_so_far=sum(h.net_score for h in scored),
    )
