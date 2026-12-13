from sqlmodel import Session, select

from app.models.hole import Hole
from app.models.hole_result import HoleResult
from app.models.match import Match
from app.models.round import Round
from app.models.round_golfer_link import RoundGolferLink
from app.services import rounds as rounds_service
from app.services import scoring_audit as scoring_audit_service
from app.utilities.handicap_systems import get_handicap_system_for_year
from tests.league_fixture import League


def rescore_stored_holes(session: Session) -> None:
    """Sets every stored hole result to what the rules give, as posting does."""
    for hole_result in session.exec(select(HoleResult)).all():
        round_db = session.get(Round, hole_result.round_id)
        link = session.exec(
            select(RoundGolferLink).where(
                RoundGolferLink.round_id == hole_result.round_id
            )
        ).first()
        hole = session.get(Hole, hole_result.hole_id)
        score = rounds_service.score_hole(
            get_handicap_system_for_year(round_db.date_played.year),
            par=hole.par,
            stroke_index=hole.stroke_index,
            gross_score=hole_result.gross_score,
            playing_handicap=link.playing_handicap,
        )
        hole_result.handicap_strokes = score.handicap_strokes
        hole_result.adjusted_gross_score = score.adjusted_gross_score
        hole_result.net_score = score.net_score
        session.add(hole_result)
    session.commit()


def test_audit_reports_hole_results_that_differ(session: Session, league: League):
    # The fixture stores no handicap strokes, but every golfer gets some
    report = scoring_audit_service.audit_stored_scores(session, 2024)

    assert report.year == 2024
    assert report.rounds_checked == 3
    assert report.rounds_skipped == 0
    assert report.hole_results_checked == 9
    assert len(report.hole_result_mismatches) == 9
    home_hole_1 = next(
        m
        for m in report.hole_result_mismatches
        if m.round_id == league.home_round_id and m.hole_number == 1
    )
    # Playing handicap 4 is 8 strokes over 18 indexes: one on stroke index 1
    assert home_hole_1.golfer_id == league.home_golfer_id
    assert home_hole_1.golfer_name == "Home Golfer"
    assert home_hole_1.playing_handicap == 4
    assert (home_hole_1.par, home_hole_1.stroke_index, home_hole_1.gross_score) == (
        4,
        1,
        3,
    )
    assert home_hole_1.stored_handicap_strokes == 0
    assert home_hole_1.expected_handicap_strokes == 1
    assert home_hole_1.stored_net_score == 3
    assert home_hole_1.expected_net_score == 2
    assert home_hole_1.stored_adjusted_gross_score == 3
    assert home_hole_1.expected_adjusted_gross_score == 3


def test_audit_finds_no_hole_mismatch_when_stored_results_follow_the_rules(
    session: Session, league: League
):
    rescore_stored_holes(session)

    report = scoring_audit_service.audit_stored_scores(session, 2024)

    assert report.hole_results_checked == 9
    assert report.hole_result_mismatches == []


def test_audit_skips_rounds_without_playing_handicap(session: Session, league: League):
    link = session.exec(
        select(RoundGolferLink).where(
            RoundGolferLink.round_id == league.tournament_round_id
        )
    ).one()
    link.playing_handicap = None
    session.add(link)
    session.commit()

    report = scoring_audit_service.audit_stored_scores(session, 2024)

    assert report.rounds_checked == 2
    assert report.rounds_skipped == 1
    assert report.hole_results_checked == 6


def test_audit_reports_match_points_that_differ(session: Session, league: League):
    report = scoring_audit_service.audit_stored_scores(session, 2024)

    # Home 4 vs away 8: the away team gets 4 strokes (8 over 18 indexes), one
    # on each hole. Hole 1: 3 vs 4-1, tie. Hole 2: 3 vs 1-1, away. Hole 3: 7 vs
    # 6-1, away. Total net 13 vs 8, away. The fixture stores 6.5 - 4.5.
    assert report.matches_checked == 1
    (mismatch,) = report.match_points_mismatches
    assert mismatch.match_id == league.match_id
    assert (mismatch.flight_name, mismatch.week) == ("Test Flight", 3)
    assert (mismatch.home_team_name, mismatch.away_team_name) == (
        "Home Team",
        "Away Team",
    )
    assert (mismatch.stored_home_score, mismatch.stored_away_score) == (6.5, 4.5)
    assert (mismatch.expected_home_score, mismatch.expected_away_score) == (0.5, 4.5)


def test_audit_finds_no_match_mismatch_when_points_follow_the_rules(
    session: Session, league: League
):
    match = session.get(Match, league.match_id)
    match.home_score, match.away_score = 0.5, 4.5
    session.add(match)
    session.commit()

    report = scoring_audit_service.audit_stored_scores(session, 2024)

    assert report.matches_checked == 1
    assert report.match_points_mismatches == []


def test_audit_skips_matches_without_rounds(session: Session, league: League):
    session.add(
        Match(
            flight_id=league.flight_id,
            week=4,
            home_team_id=league.home_team_id,
            away_team_id=league.away_team_id,
        )
    )
    session.commit()

    report = scoring_audit_service.audit_stored_scores(session, 2024)

    assert report.matches_checked == 1
    assert report.matches_skipped == 1


def test_audit_of_a_year_without_scores(session: Session, league: League):
    report = scoring_audit_service.audit_stored_scores(session, 2020)

    assert report.rounds_checked == 0
    assert report.hole_results_checked == 0
    assert report.matches_checked == 0
    assert report.hole_result_mismatches == []
    assert report.match_points_mismatches == []


def test_audit_changes_nothing(session: Session, league: League):
    scoring_audit_service.audit_stored_scores(session, 2024)

    assert not session.dirty
    session.rollback()
    match = session.get(Match, league.match_id)
    assert (match.home_score, match.away_score) == (6.5, 4.5)
    hole_results = session.exec(
        select(HoleResult).where(HoleResult.round_id == league.home_round_id)
    ).all()
    assert all(h.handicap_strokes == 0 for h in hole_results)


def test_audit_skips_match_with_round_without_playing_handicap(
    session: Session, league: League
):
    link = session.exec(
        select(RoundGolferLink).where(RoundGolferLink.round_id == league.away_round_id)
    ).one()
    link.playing_handicap = None
    session.add(link)
    session.commit()

    report = scoring_audit_service.audit_stored_scores(session, 2024)

    assert report.matches_checked == 0
    assert report.matches_skipped == 1


def test_audit_skips_match_whose_rounds_have_different_holes(
    session: Session, league: League
):
    session.delete(
        session.exec(
            select(HoleResult).where(HoleResult.round_id == league.away_round_id)
        ).first()
    )
    session.commit()

    report = scoring_audit_service.audit_stored_scores(session, 2024)

    assert report.matches_checked == 0
    assert report.matches_skipped == 1


def test_audit_skips_match_whose_rounds_have_no_holes(session: Session, league: League):
    for round_id in (league.home_round_id, league.away_round_id):
        for hole_result in session.exec(
            select(HoleResult).where(HoleResult.round_id == round_id)
        ).all():
            session.delete(hole_result)
    session.commit()

    report = scoring_audit_service.audit_stored_scores(session, 2024)

    assert report.matches_checked == 0
    assert report.matches_skipped == 1
