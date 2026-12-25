"""Scoring rules: validating rounds and matches, and match points (#431)."""

from datetime import datetime

from app.models.hole_result import (
    HoleResultValidationRequest,
    HoleResultValidationResponse,
)
from app.models.match import (
    MatchData,
    MatchHoleResult,
    MatchHoleWinner,
    MatchProgress,
    MatchValidationRequest,
    MatchValidationResponse,
)
from app.models.round import (
    RoundResults,
    RoundValidationRequest,
    RoundValidationResponse,
)
from app.utilities.handicap_systems import get_handicap_system_for_year


def validate_round(round: RoundValidationRequest) -> RoundValidationResponse:
    """Determines whether a given round is valid under the relevant handicap system.

    Checks whether the gross score is strictly positive and less than the max allowed.
    Aggregates per-hole validity into round validity.

    Parameters
    ----------
    round: RoundValidationRequest
        round data to be validated

    Returns
    -------
    response: RoundValidationResponse
        round data with validation

    """
    ahs = get_handicap_system_for_year(round.date_played.year)

    # Prepare round response
    round_response = RoundValidationResponse(
        date_played=round.date_played, course_handicap=round.course_handicap
    )

    for hole in round.holes:
        # Compute handicapping scores for this hole
        handicap_strokes = ahs.compute_hole_handicap_strokes(
            hole.stroke_index, round.course_handicap
        )
        adjusted_gross_score = ahs.compute_hole_adjusted_gross_score(
            hole.par, hole.stroke_index, hole.gross_score, round.course_handicap
        )
        net_score = hole.gross_score - handicap_strokes
        max_gross_score = ahs.compute_hole_maximum_strokes(hole.par, handicap_strokes)

        # Populate hole validation response
        hole_response = HoleResultValidationResponse(
            number=hole.number,
            par=hole.par,
            stroke_index=hole.stroke_index,
            gross_score=hole.gross_score,
            handicap_strokes=handicap_strokes,
            adjusted_gross_score=adjusted_gross_score,
            net_score=net_score,
            max_gross_score=max_gross_score,
        )

        # Update validity for this hole
        hole_response.is_valid = (
            hole_response.gross_score > 0
            and hole_response.gross_score <= hole_response.max_gross_score
        )

        # Add hole to round response
        round_response.holes.append(hole_response)

    # Update validity for this round and return
    round_response.is_valid = all([hole.is_valid for hole in round_response.holes])
    return round_response


def validate_match(match: MatchValidationRequest) -> MatchValidationResponse:
    """Determines whether a given match is valid under the relevant handicap system.

    Validates each round.
    Determines per-hole winning team and each team's match score.
    Aggregates per-round validity into match validity.

    Parameters
    ----------
    match: MatchValidationRequest
        match data to be validated

    Returns
    -------
    response: MatchValidationResponse
        match data with validation

    """
    date_played = match.home_team_rounds[0].date_played

    # Validate rounds
    home_team_round_responses: list[RoundValidationResponse] = []
    for home_team_round in match.home_team_rounds:
        home_team_round_responses.append(validate_round(home_team_round))

    away_team_round_responses: list[RoundValidationResponse] = []
    for away_team_round in match.away_team_rounds:
        away_team_round_responses.append(validate_round(away_team_round))

    # Initialize match response, check for match validity
    match_response = MatchValidationResponse(
        home_team_rounds=home_team_round_responses,
        away_team_rounds=away_team_round_responses,
    )
    match_response.is_valid = all(
        [response.is_valid for response in home_team_round_responses]
    ) and all([response.is_valid for response in away_team_round_responses])

    if match_response.is_valid:
        (
            match_response.hole_results,
            match_response.home_team_score,
            match_response.away_team_score,
        ) = compute_match_results(
            home_team_rounds=home_team_round_responses,
            away_team_rounds=away_team_round_responses,
            date_played=date_played,
        )

    # Return populated match response
    return match_response


def compute_match_results(
    home_team_rounds: list[RoundValidationResponse],
    away_team_rounds: list[RoundValidationResponse],
    date_played: datetime,
) -> tuple[list[MatchHoleResult], float, float]:
    """Hole-by-hole results and points for a match, from its scored rounds.

    Team handicap strokes on each hole come from the difference between the
    teams' summed course handicaps, allocated on the first home round's stroke
    indexes. Doesn't check score validity: see validate_match.

    Returns
    -------
    hole_results: list[MatchHoleResult]
        team gross, strokes, net and winner for each hole
    home_score: float
        points earned by home team
    away_score: float
        points earned by away team

    """
    ahs = get_handicap_system_for_year(date_played.year)
    home_team_course_handicaps = [r.course_handicap for r in home_team_rounds]
    away_team_course_handicaps = [r.course_handicap for r in away_team_rounds]

    hole_results: list[MatchHoleResult] = []
    for hole_idx in range(len(home_team_rounds[0].holes)):
        (
            home_team_handicap_strokes,
            away_team_handicap_strokes,
        ) = ahs.compute_match_team_hole_handicap_strokes(
            stroke_index=home_team_rounds[0].holes[hole_idx].stroke_index,
            team_course_handicaps=home_team_course_handicaps,
            opponent_course_handicaps=away_team_course_handicaps,
        )
        hole_results.append(
            ahs.compute_match_hole_result(
                home_team_gross_scores=[
                    r.holes[hole_idx].gross_score for r in home_team_rounds
                ],
                home_team_handicap_strokes=home_team_handicap_strokes,
                away_team_gross_scores=[
                    r.holes[hole_idx].gross_score for r in away_team_rounds
                ],
                away_team_handicap_strokes=away_team_handicap_strokes,
            )
        )

    # Total net uses the team handicap strokes for each hole, not each
    # golfer's own strokes (#431, D1)
    (home_score, away_score) = compute_match_score(
        hole_winners=[r.winner for r in hole_results],
        home_net_scores=[r.home_team_net_score for r in hole_results],
        away_net_scores=[r.away_team_net_score for r in hole_results],
        date_played=date_played,
    )
    return hole_results, home_score, away_score


def compute_match_progress(
    hole_results: list[MatchHoleResult],
    home_team_rounds: list[RoundValidationResponse],
    away_team_rounds: list[RoundValidationResponse],
    date_played: datetime,
) -> MatchProgress:
    """The match so far (#488): hole points and team net totals over the holes
    every golfer has a valid score on, entered in any order. A hole with a
    score missing isn't counted, so it isn't a tie. With every score in, the
    hole points plus the total net points are the match score."""
    ahs = get_handicap_system_for_year(date_played.year)
    rounds = home_team_rounds + away_team_rounds
    complete = [
        idx
        for idx in range(len(hole_results))
        if all(r.holes[idx].gross_score > 0 and r.holes[idx].is_valid for r in rounds)
    ]
    home_points = away_points = 0.0
    for idx in complete:
        winner = hole_results[idx].winner
        if winner == MatchHoleWinner.HOME:
            home_points += ahs.match_points_for_winning_hole
            away_points += ahs.match_points_for_losing_hole
        elif winner == MatchHoleWinner.AWAY:
            home_points += ahs.match_points_for_losing_hole
            away_points += ahs.match_points_for_winning_hole
        else:
            home_points += ahs.match_points_for_tying_hole
            away_points += ahs.match_points_for_tying_hole
    return MatchProgress(
        holes_complete=[home_team_rounds[0].holes[idx].number for idx in complete],
        home_hole_points=home_points,
        away_hole_points=away_points,
        home_net_total=sum(hole_results[idx].home_team_net_score for idx in complete),
        away_net_total=sum(hole_results[idx].away_team_net_score for idx in complete),
    )


def compute_match_score(
    hole_winners: list[MatchHoleWinner],
    home_net_scores: list[int],
    away_net_scores: list[int],
    date_played: datetime,
):
    """Computes match score based on hole-by-hole winners and team net scores.

    The team with the lower total net (the sum of the net scores given) wins
    the total-net points.

    Parameters
    ----------
    hole_winners: list[MatchHoleWinner]
        winning team for each hole of the match
    home_net_scores: list[int]
        home team net scores to total: the team net score on each hole
        (team gross minus the team handicap strokes)
    away_net_scores: list[int]
        away team net scores to total, as for the home team
    date_played: datetime
        date that the match was played

    Returns
    -------
    home_score: float
        points earned by home team
    away_score: float
        points earned by away team

    """
    ahs = get_handicap_system_for_year(date_played.year)

    # Initialize team scores
    home_score = 0.0
    away_score = 0.0

    # Add points based on hole-by-hole results
    for winner in hole_winners:
        if winner == MatchHoleWinner.HOME:
            home_score += ahs.match_points_for_winning_hole
            away_score += ahs.match_points_for_losing_hole
        elif winner == MatchHoleWinner.AWAY:
            home_score += ahs.match_points_for_losing_hole
            away_score += ahs.match_points_for_winning_hole
        else:
            home_score += ahs.match_points_for_tying_hole
            away_score += ahs.match_points_for_tying_hole

    # Add points based on team net results
    home_team_net_score = sum(home_net_scores)
    away_team_net_score = sum(away_net_scores)
    if home_team_net_score < away_team_net_score:
        home_score += ahs.match_points_for_winning_total_net_score
        away_score += ahs.match_points_for_losing_total_net_score
    elif away_team_net_score < home_team_net_score:
        home_score += ahs.match_points_for_losing_total_net_score
        away_score += ahs.match_points_for_winning_total_net_score
    else:
        home_score += ahs.match_points_for_tying_total_net_score
        away_score += ahs.match_points_for_tying_total_net_score

    return (home_score, away_score)


def score_stored_match(
    match: MatchData,
) -> tuple[list[MatchHoleResult], float, float] | None:
    """Hole results and points from a match's stored rounds (gross scores and
    playing handicaps), or None if they can't be scored as a match: a team
    without rounds, a round without a playing handicap, or rounds with
    different numbers of holes."""
    rounds = match.rounds or []
    home_rounds = [r for r in rounds if r.team_id == match.home_team_id]
    away_rounds = [r for r in rounds if r.team_id == match.away_team_id]
    if not home_rounds or not away_rounds:
        return None
    if any(r.golfer_playing_handicap is None for r in home_rounds + away_rounds):
        return None
    hole_counts = {len(r.holes) for r in home_rounds + away_rounds}
    if len(hole_counts) != 1 or 0 in hole_counts:
        return None

    return compute_match_results(
        home_team_rounds=[_score_stored_round(r) for r in home_rounds],
        away_team_rounds=[_score_stored_round(r) for r in away_rounds],
        date_played=home_rounds[0].date_played,
    )


def _score_stored_round(round_results: RoundResults) -> RoundValidationResponse:
    return validate_round(
        RoundValidationRequest(
            date_played=round_results.date_played,
            course_handicap=round_results.golfer_playing_handicap,
            holes=[
                HoleResultValidationRequest(
                    number=hole.number,
                    par=hole.par,
                    stroke_index=hole.stroke_index,
                    gross_score=hole.gross_score,
                )
                for hole in sorted(round_results.holes, key=lambda h: h.number)
            ],
        )
    )
