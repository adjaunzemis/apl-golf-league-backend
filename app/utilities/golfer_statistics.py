from collections.abc import Iterable
from typing import Protocol

from app.models.golfer import (
    GolferStatistics,
    GolferStatisticsOLD,
    GolferStatisticsScoring,
)
from app.models.match import MatchData
from app.models.round import RoundResults


def compute_golfer_statistics_for_rounds(
    golfer_id: int, rounds: list[RoundResults]
) -> GolferStatisticsOLD:
    """
    Computes statistics for the given golfer from the given rounds.

    Filters rounds by golfer_id before processing statistics.

    Parameters
    ----------
    golfer_id : int
        golfer identifier
    rounds : list of RoundResults
        rounds to process for statistics

    Returns
    -------
    stats : GolferStatistics
        statistics computed from rounds for the given golfer

    """
    stats = GolferStatisticsOLD()
    for round in rounds:
        if round.golfer_id == golfer_id:
            stats.num_rounds += 1
            stats.num_holes += len(round.holes)
            stats.avg_gross_score += (
                round.gross_score - stats.avg_gross_score
            ) / stats.num_rounds
            stats.avg_net_score += (
                round.net_score - stats.avg_net_score
            ) / stats.num_rounds
            for hole in round.holes:
                if hole.gross_score == 1:
                    stats.num_aces += 1
                elif hole.gross_score == (hole.par - 3):
                    stats.num_albatrosses += 1
                elif hole.gross_score == (hole.par - 2):
                    stats.num_eagles += 1
                elif hole.gross_score == (hole.par - 1):
                    stats.num_birdies += 1
                elif hole.gross_score == hole.par:
                    stats.num_pars += 1
                elif hole.gross_score == (hole.par + 1):
                    stats.num_bogeys += 1
                elif hole.gross_score == (hole.par + 2):
                    stats.num_double_bogeys += 1
                elif hole.gross_score > (hole.par + 2):
                    stats.num_others += 1
    return stats


def compute_golfer_statistics_for_matches(
    golfer_id: int, matches: list[MatchData]
) -> GolferStatisticsOLD:
    """
    Extracts rounds for given golfer from given matches, computes statistics.

    Filters rounds by golfer_id before processing statistics.

    Parameters
    ----------
    golfer_id : int
        golfer identifier in database
    matches : list of MatchData
        matches containing rounds to analyze

    Returns
    -------
    stats : GolferStatistics
        statistics computed from rounds for the given golfer

    """
    rounds = []
    for match in matches:
        rounds.extend([round for round in match.rounds if round.golfer_id == golfer_id])
    return compute_golfer_statistics_for_rounds(golfer_id, rounds)


class HoleScore(Protocol):
    par: int
    gross_score: int
    net_score: int


def _count_hole(scoring: GolferStatisticsScoring, score: int, par: int) -> None:
    """Counts one hole score in its bucket (ace, birdie, par, ...)."""
    if score <= 1:
        scoring.num_aces += 1
    elif score == par - 3:
        scoring.num_albatrosses += 1
    elif score == par - 2:
        scoring.num_eagles += 1
    elif score == par - 1:
        scoring.num_birdies += 1
    elif score == par:
        scoring.num_pars += 1
    elif score == par + 1:
        scoring.num_bogeys += 1
    elif score == par + 2:
        scoring.num_double_bogeys += 1
    elif score > par + 2:
        scoring.num_others += 1


def add_round(stats: GolferStatistics, holes: Iterable[HoleScore]) -> None:
    """Adds one round's hole scores to a golfer's running statistics."""
    stats.num_rounds += 1
    par = gross_score = net_score = 0
    for hole in holes:
        stats.num_holes += 1
        par += hole.par
        gross_score += hole.gross_score
        net_score += hole.net_score
        _count_hole(stats.gross_scoring, hole.gross_score, hole.par)
        _count_hole(stats.net_scoring, hole.net_score, hole.par)

        if hole.par in (3, 4, 5):
            num_holes_attr = f"num_par_{hole.par}_holes"
            num_holes = getattr(stats, num_holes_attr) + 1
            setattr(stats, num_holes_attr, num_holes)
            avg_attr = f"avg_par_{hole.par}_score"
            for scoring, score in (
                (stats.gross_scoring, hole.gross_score),
                (stats.net_scoring, hole.net_score),
            ):
                avg = getattr(scoring, avg_attr)
                setattr(scoring, avg_attr, avg + (score - avg) / num_holes)

    for scoring, score in (
        (stats.gross_scoring, gross_score),
        (stats.net_scoring, net_score),
    ):
        scoring.avg_score += (score - scoring.avg_score) / stats.num_rounds
        scoring.avg_score_to_par += (
            (score - par) - scoring.avg_score_to_par
        ) / stats.num_rounds
