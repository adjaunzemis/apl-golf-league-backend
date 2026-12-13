from dataclasses import dataclass
from datetime import datetime, timezone

import pytest
from sqlmodel import Session

from app.models.course import Course
from app.models.division import Division
from app.models.flight import Flight
from app.models.flight_division_link import FlightDivisionLink
from app.models.flight_team_link import FlightTeamLink
from app.models.golfer import Golfer, GolferAffiliation
from app.models.hole import Hole
from app.models.hole_result import HoleResult
from app.models.match import Match
from app.models.match_round_link import MatchRoundLink
from app.models.round import Round, RoundType, ScoringType
from app.models.round_golfer_link import RoundGolferLink
from app.models.team import Team
from app.models.team_golfer_link import TeamGolferLink, TeamRole
from app.models.tee import Tee, TeeGender
from app.models.tournament import Tournament
from app.models.tournament_division_link import TournamentDivisionLink
from app.models.tournament_round_link import TournamentRoundLink
from app.models.tournament_team_link import TournamentTeamLink
from app.models.track import Track

# Hole number -> par, for both tees
HOLE_PARS = {1: 4, 2: 3, 3: 5}


@dataclass
class League:
    """Identifiers of the records created by the `league` fixture."""

    course_id: int
    track_id: int
    mens_tee_id: int
    ladies_tee_id: int
    flight_division_id: int
    tournament_division_id: int
    flight_id: int
    other_flight_id: int
    tournament_id: int
    home_team_id: int
    away_team_id: int
    tournament_team_id: int
    home_golfer_id: int
    away_golfer_id: int
    tournament_golfer_id: int
    match_id: int
    home_round_id: int
    away_round_id: int
    tournament_round_id: int


def _add(session: Session, *records):
    for record in records:
        session.add(record)
    session.flush()
    return records if len(records) > 1 else records[0]


def _add_round(
    session: Session,
    tee: Tee,
    holes: dict[int, Hole],
    golfer: Golfer,
    round_type: RoundType,
    gross_scores: dict[int, int],
    playing_handicap: int,
) -> Round:
    rnd = _add(
        session,
        Round(
            tee_id=tee.id,
            type=round_type,
            scoring_type=ScoringType.INDIVIDUAL,
            date_played=datetime(2024, 6, 1, tzinfo=timezone.utc),
            date_updated=datetime(2024, 6, 2, tzinfo=timezone.utc),
        ),
    )
    _add(
        session,
        RoundGolferLink(
            round_id=rnd.id, golfer_id=golfer.id, playing_handicap=playing_handicap
        ),
    )
    # Insert hole results out of hole-number order to exercise sorting
    for number in (3, 1, 2):
        gross = gross_scores[number]
        _add(
            session,
            HoleResult(
                round_id=rnd.id,
                hole_id=holes[number].id,
                handicap_strokes=0,
                gross_score=gross,
                adjusted_gross_score=gross,
                net_score=gross,
            ),
        )
    return rnd


@pytest.fixture()
def league(session: Session) -> League:
    """A small league: one course, a flight with one match, and a tournament."""
    course = _add(session, Course(name="Test Course", year=2024))
    track = _add(session, Track(name="Front", course_id=course.id))
    mens_tee, ladies_tee = _add(
        session,
        Tee(
            name="Blue",
            gender=TeeGender.MENS,
            rating=35.5,
            slope=125,
            par=12,
            color="blue",
            track_id=track.id,
        ),
        Tee(
            name="Red",
            gender=TeeGender.LADIES,
            rating=34.0,
            slope=118,
            par=12,
            color=None,
            track_id=track.id,
        ),
    )
    tee_holes: dict[int, dict[int, Hole]] = {}
    for tee in (mens_tee, ladies_tee):
        tee_holes[tee.id] = {
            number: _add(
                session,
                Hole(
                    number=number,
                    par=par,
                    yardage=100 * par,
                    stroke_index=number,
                    tee_id=tee.id,
                ),
            )
            for number, par in HOLE_PARS.items()
        }

    flight_division, tournament_division = _add(
        session,
        Division(
            name="Middle",
            gender=TeeGender.MENS,
            primary_tee_id=mens_tee.id,
            secondary_tee_id=ladies_tee.id,
        ),
        Division(
            name="Forward",
            gender=TeeGender.LADIES,
            primary_tee_id=ladies_tee.id,
            secondary_tee_id=mens_tee.id,
        ),
    )

    flight_kwargs = dict(
        secretary="Secretary",
        signup_start_date=datetime(2024, 3, 1, tzinfo=timezone.utc),
        signup_stop_date=datetime(2024, 4, 1, tzinfo=timezone.utc),
        start_date=datetime(2024, 5, 1, tzinfo=timezone.utc),
        weeks=10,
    )
    flight, other_flight = _add(
        session,
        Flight(name="Test Flight", year=2024, course_id=course.id, **flight_kwargs),
        Flight(name="Old Flight", year=2023, course_id=None, **flight_kwargs),
    )
    # TournamentData rejects None for these optional columns, so populate them
    tournament = _add(
        session,
        Tournament(
            name="Test Tournament",
            year=2024,
            date=datetime(2024, 7, 1, tzinfo=timezone.utc),
            course_id=course.id,
            logo_url="logo.png",
            secretary="Secretary",
            secretary_email="secretary@example.com",
            secretary_phone="555-0100",
            signup_start_date=datetime(2024, 5, 1, tzinfo=timezone.utc),
            signup_stop_date=datetime(2024, 6, 1, tzinfo=timezone.utc),
            members_entry_fee=50.0,
            non_members_entry_fee=60.0,
        ),
    )
    _add(
        session,
        FlightDivisionLink(flight_id=flight.id, division_id=flight_division.id),
        TournamentDivisionLink(
            tournament_id=tournament.id, division_id=tournament_division.id
        ),
    )

    home_team, away_team, tournament_team = _add(
        session, Team(name="Home Team"), Team(name="Away Team"), Team(name="Tee Party")
    )
    _add(
        session,
        FlightTeamLink(flight_id=flight.id, team_id=home_team.id),
        FlightTeamLink(flight_id=flight.id, team_id=away_team.id),
        TournamentTeamLink(tournament_id=tournament.id, team_id=tournament_team.id),
    )

    home_golfer, away_golfer, tournament_golfer = _add(
        session,
        Golfer(
            name="Home Golfer",
            affiliation=GolferAffiliation.APL_EMPLOYEE,
            email="home@example.com",
            handicap_index=10.2,
            handicap_index_updated=datetime(2024, 5, 15, tzinfo=timezone.utc),
        ),
        Golfer(name="Away Golfer", affiliation=GolferAffiliation.APL_EMPLOYEE),
        Golfer(name="Tournament Golfer", affiliation=GolferAffiliation.APL_RETIREE),
    )
    _add(
        session,
        TeamGolferLink(
            team_id=home_team.id,
            golfer_id=home_golfer.id,
            division_id=flight_division.id,
            role=TeamRole.CAPTAIN,
        ),
        TeamGolferLink(
            team_id=away_team.id,
            golfer_id=away_golfer.id,
            division_id=flight_division.id,
            role=TeamRole.PLAYER,
        ),
        TeamGolferLink(
            team_id=tournament_team.id,
            golfer_id=tournament_golfer.id,
            division_id=tournament_division.id,
            role=TeamRole.CAPTAIN,
        ),
    )

    match = _add(
        session,
        Match(
            flight_id=flight.id,
            week=3,
            home_team_id=home_team.id,
            away_team_id=away_team.id,
            home_score=6.5,
            away_score=4.5,
        ),
    )
    # Home golfer: birdie, par, double bogey. Away golfer: par, ace, bogey.
    home_round = _add_round(
        session,
        mens_tee,
        tee_holes[mens_tee.id],
        home_golfer,
        RoundType.FLIGHT,
        {1: 3, 2: 3, 3: 7},
        playing_handicap=4,
    )
    away_round = _add_round(
        session,
        mens_tee,
        tee_holes[mens_tee.id],
        away_golfer,
        RoundType.FLIGHT,
        {1: 4, 2: 1, 3: 6},
        playing_handicap=8,
    )
    _add(
        session,
        MatchRoundLink(match_id=match.id, round_id=home_round.id, team_id=home_team.id),
        MatchRoundLink(match_id=match.id, round_id=away_round.id, team_id=away_team.id),
    )

    tournament_round = _add_round(
        session,
        ladies_tee,
        tee_holes[ladies_tee.id],
        tournament_golfer,
        RoundType.TOURNAMENT,
        {1: 5, 2: 4, 3: 5},
        playing_handicap=12,
    )
    _add(
        session,
        TournamentRoundLink(tournament_id=tournament.id, round_id=tournament_round.id),
    )
    session.commit()

    return League(
        course_id=course.id,
        track_id=track.id,
        mens_tee_id=mens_tee.id,
        ladies_tee_id=ladies_tee.id,
        flight_division_id=flight_division.id,
        tournament_division_id=tournament_division.id,
        flight_id=flight.id,
        other_flight_id=other_flight.id,
        tournament_id=tournament.id,
        home_team_id=home_team.id,
        away_team_id=away_team.id,
        tournament_team_id=tournament_team.id,
        home_golfer_id=home_golfer.id,
        away_golfer_id=away_golfer.id,
        tournament_golfer_id=tournament_golfer.id,
        match_id=match.id,
        home_round_id=home_round.id,
        away_round_id=away_round.id,
        tournament_round_id=tournament_round.id,
    )


def set_playing_handicap(
    session: Session, tee_id: int, golfer_id: int, playing_handicap: int
) -> None:
    """Gives the golfer the handicap index that plays to `playing_handicap` on
    the tee, which is rated at its par. The fixture's tees are 3-hole tees with
    9-hole ratings, so without this every playing handicap would be over 20.
    For tests of server-computed playing handicaps (#433)."""
    from app.utilities.apl_handicap_system import APLHandicapSystem

    tee = session.get(Tee, tee_id)
    tee.rating = float(sum(HOLE_PARS.values()))
    golfer = session.get(Golfer, golfer_id)
    golfer.handicap_index = round(playing_handicap * 113 / tee.slope, 1)
    assert (
        APLHandicapSystem().compute_playing_handicap(
            par=sum(HOLE_PARS.values()),
            rating=tee.rating,
            slope=tee.slope,
            handicap_index=golfer.handicap_index,
        )
        == playing_handicap
    )
    session.add_all([tee, golfer])
    session.commit()
