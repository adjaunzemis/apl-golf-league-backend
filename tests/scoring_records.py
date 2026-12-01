"""Helpers for building golfer scoring records in handicap tests.

Rounds are played on a single-hole tee with rating 72.0 and slope 113, so a
round's score differential is simply its gross score minus 72.
"""

from datetime import datetime, timedelta, timezone

from sqlmodel import Session

from app.models.course import Course
from app.models.golfer import Golfer, GolferAffiliation
from app.models.hole import Hole
from app.models.hole_result import HoleResult
from app.models.qualifying_score import QualifyingScore, QualifyingScoreType
from app.models.round import Round, RoundType, ScoringType
from app.models.round_golfer_link import RoundGolferLink
from app.models.tee import Tee, TeeGender
from app.models.track import Track

RATING = 72.0
SLOPE = 113


def today() -> datetime:
    """Midnight today (UTC)."""
    now = datetime.now(timezone.utc)
    return datetime(now.year, now.month, now.day, tzinfo=timezone.utc)


def days_ago(days: int) -> datetime:
    return today() - timedelta(days=days)


class ScoringRecord:
    def __init__(self, session: Session):
        self.session = session
        course = Course(name="Course", year=2024)
        session.add(course)
        session.flush()
        track = Track(name="Track", course_id=course.id)
        session.add(track)
        session.flush()
        self.tee = Tee(
            name="Tee",
            gender=TeeGender.MENS,
            rating=RATING,
            slope=SLOPE,
            par=72,
            track_id=track.id,
        )
        session.add(self.tee)
        session.flush()
        self.hole = Hole(
            number=1, par=72, yardage=6000, stroke_index=1, tee_id=self.tee.id
        )
        self.golfer = Golfer(name="Golfer", affiliation=GolferAffiliation.APL_EMPLOYEE)
        session.add_all([self.hole, self.golfer])
        session.commit()

    def add_round(
        self,
        date_played: datetime,
        differential: float,
        scoring_type: ScoringType = ScoringType.INDIVIDUAL,
        playing_handicap: int = 10,
    ) -> Round:
        gross = int(RATING + differential)
        rnd = Round(
            tee_id=self.tee.id,
            type=RoundType.FLIGHT,
            scoring_type=scoring_type,
            date_played=date_played,
            date_updated=date_played,
        )
        self.session.add(rnd)
        self.session.flush()
        self.session.add_all(
            [
                RoundGolferLink(
                    round_id=rnd.id,
                    golfer_id=self.golfer.id,
                    playing_handicap=playing_handicap,
                ),
                HoleResult(
                    round_id=rnd.id,
                    hole_id=self.hole.id,
                    handicap_strokes=0,
                    gross_score=gross,
                    adjusted_gross_score=gross,
                    net_score=gross,
                ),
            ]
        )
        self.session.commit()
        return rnd

    def add_qualifying_score(
        self, year: int, date_played: datetime, differential: float
    ) -> QualifyingScore:
        score = QualifyingScore(
            golfer_id=self.golfer.id,
            year=year,
            type=QualifyingScoreType.QUALIFYING_ROUND,
            score_differential=differential,
            date_updated=date_played,
            date_played=date_played,
            course_name="Qualifying Course",
        )
        self.session.add(score)
        self.session.commit()
        return score
