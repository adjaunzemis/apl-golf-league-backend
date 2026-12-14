"""Tournament team and individual scores (#436): pure rules, no database."""

from app.models.round import RoundResults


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
