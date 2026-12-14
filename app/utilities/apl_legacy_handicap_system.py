import math

import numpy as np

from app.models.match import MatchHoleResult, MatchHoleWinner
from app.utilities.world_handicap_system import WorldHandicapSystem


class APLLegacyHandicapSystem(WorldHandicapSystem):
    """
    Legacy implementation of the APL golf league handicap system.

    Similar to USGA/WHS with some adjustments for 9-hole league play.

    All score differentials are computed over 9-hole rounds, so the handicap
    index is a 9-hole handicap index.

    Handicap index calculation uses fewer scores from scoring record, which is
    the latest 10 score differentials.

    For maximum score per hole, uses pre-2020 USGA equitable stroke control.

    References:
    - APL Golf League Handicapping: http://aplgolfleague.com/APL_Golf/handicap.html

    """

    def compute_hole_maximum_score(
        self, par: int, stroke_index: int, course_handicap: int | None = None
    ) -> int:
        # Reference: USGA Equitable Stroke Control (prior to 2020)
        # Note: This has already taken into account 9-hole course handicaps with 18-hole stroke indexes,
        # do not multiply course handicap by two!
        if course_handicap is None:
            return 10
        if course_handicap <= 4:
            return par + 2
        elif course_handicap <= 9:
            return 7
        elif course_handicap <= 14:
            return 8
        elif course_handicap <= 19:
            return 9
        else:
            return 10

    def compute_playing_handicap(
        self,
        par: int,
        rating: float,
        slope: int,
        handicap_index: float | None,
        allowance: float = 1.0,
    ) -> int | None:
        """
        Computes a golfer's playing handicap on a 9-hole tee.

        The course handicap (index x slope/113 + rating - par), times the
        allowance, rounded half up,
        as JavaScript's Math.round does, so 8.5 gives 9 and -2.5 gives -2
        (#431, D2). Python's round() (half to even) would change stored values.

        Parameters
        ----------
        par : int
            tee par
        rating : float
            tee course rating
        slope : int
            tee slope rating
        handicap_index : float | None
            golfer's 9-hole handicap index, or None if not established
        allowance : float, optional
            share of the course handicap played, e.g. 0.7 in a shamble
            (see get_handicap_allowance), applied before rounding
            Default: 1.0

        Returns
        -------
        playing_handicap : int | None
            playing handicap, or None without a handicap index

        """
        if handicap_index is None:
            return None
        course_handicap = self.compute_course_handicap(
            par=par, rating=rating, slope=slope, handicap_index=handicap_index
        )
        if allowance != 1.0:
            course_handicap = allowance * course_handicap
        return math.floor(course_handicap + 0.5)

    def compute_hole_maximum_strokes(self, par: int, handicap_strokes: int) -> int:
        """
        Computes maximum strokes allowed per league rules: double par + handicap strokes

        This is separate from the maximum score for handicapping purposes.

        Parameters
        ----------
        par : int
            hole par
        handicap_strokes : int
            number of handicap strokes given to the relevant golfer on this hole

        Returns
        -------
        max_strokes : int
            maximum number of strokes allowed per league rules: double par + handicap strokes

        """
        return 2 * par + handicap_strokes

    def compute_hole_handicap_strokes(
        self, stroke_index: int, course_handicap: int
    ) -> int:
        # Similar to WHS, but using 9-hole playing handicaps
        return super().compute_hole_handicap_strokes(
            stroke_index=stroke_index, course_handicap=course_handicap * 2
        )

    def compute_match_team_hole_handicap_strokes(
        self,
        stroke_index: int,
        team_course_handicaps: list[int],
        opponent_course_handicaps: list[int],
    ) -> tuple[int, int]:
        """Computes number of strokes a team receives on a hole for a match.

        Considers course handicaps for both teams and stroke index for the hole.

        Parameters
        ----------
        stroke_index: int
            hole stroke index
        team_course_handicaps: list[int]
            course handicaps for players on this team
        opponent_course_handicaps: list[int]
            course handicaps for players on the opposing team

        Returns
        -------
        team_handicap_strokes: int
            number of handicap strokes received by this team on this hole
        opponent_handicap_strokes: int
            number of handicap strokes received by the opposing team on this hole

        """
        team_handicap = sum(team_course_handicaps)
        opponent_handicap = sum(opponent_course_handicaps)

        team_handicap_strokes = 0
        if team_handicap > opponent_handicap:
            team_handicap_strokes = self.compute_hole_handicap_strokes(
                stroke_index=stroke_index,
                course_handicap=team_handicap - opponent_handicap,
            )

        opponent_handicap_strokes = 0
        if opponent_handicap > team_handicap:
            opponent_handicap_strokes = self.compute_hole_handicap_strokes(
                stroke_index=stroke_index,
                course_handicap=opponent_handicap - team_handicap,
            )

        return (team_handicap_strokes, opponent_handicap_strokes)

    def compute_qualifying_hole_maximum_score(self, par: int) -> int:
        """The most a hole counts in a qualifying round, played before the
        golfer has a league index (#437): par + 5."""
        return par + 5

    def compute_handicap_index(self, record: list[float]) -> float:
        # Reference: APL Golf League Handicapping
        record_sorted = np.sort(record)
        if len(record) < 4:
            score_diffs_avg = record_sorted[0]
        elif len(record) < 6:
            score_diffs_avg = np.mean(record_sorted[0:2])
        elif len(record) < 8:
            score_diffs_avg = np.mean(record_sorted[0:3])
        elif len(record) < 10:
            score_diffs_avg = np.mean(record_sorted[0:4])
        else:
            score_diffs_avg = np.mean(record_sorted[0:5])
        return min(
            math.floor((0.96 * score_diffs_avg) * 10.0) / 10.0,
            self.maximum_handicap_index,
        )  # truncate to nearest tenth

    def compute_match_hole_result(
        self,
        home_team_gross_scores: list[int],
        home_team_handicap_strokes: int,
        away_team_gross_scores: list[int],
        away_team_handicap_strokes: int,
    ) -> MatchHoleResult:
        result = MatchHoleResult(
            home_team_gross_score=sum(home_team_gross_scores),
            home_team_net_score=sum(home_team_gross_scores)
            - home_team_handicap_strokes,
            home_team_handicap_strokes=home_team_handicap_strokes,
            away_team_gross_score=sum(away_team_gross_scores),
            away_team_net_score=sum(away_team_gross_scores)
            - away_team_handicap_strokes,
            away_team_handicap_strokes=away_team_handicap_strokes,
            winner=MatchHoleWinner.TIE,
        )
        if result.home_team_net_score < result.away_team_net_score:
            result.winner = MatchHoleWinner.HOME
        elif result.away_team_net_score < result.home_team_net_score:
            result.winner = MatchHoleWinner.AWAY
        return result

    def get_handicap_allowance(self, is_shamble: bool = False) -> float:
        """
        Determines the handicap allowance for a round given the type of event being played.

        Returns
        -------
        allowance : float
            scaling factor for handicaps in this scoring mode, in range [0, 1]

        """
        if is_shamble:
            return 0.7
        return 1.0

    @property
    def maximum_handicap_index(self) -> float:
        # Reference: APL Golf League Handicapping
        return 30.0

    @property
    def match_points_for_winning_hole(self) -> float:
        return 1.0

    @property
    def match_points_for_tying_hole(self) -> float:
        return 0.5

    @property
    def match_points_for_losing_hole(self) -> float:
        return 0.0

    @property
    def match_points_for_winning_total_net_score(self) -> float:
        return 2.0

    @property
    def match_points_for_tying_total_net_score(self) -> float:
        return 1.0

    @property
    def match_points_for_losing_total_net_score(self) -> float:
        return 0.0
