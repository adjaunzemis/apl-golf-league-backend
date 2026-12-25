from datetime import date

from app.models.highlight import HighlightKind, HoleFacts, MatchFacts, RoundFacts
from app.services import highlight_rules as rules

DAY = date(2024, 6, 10)


def round_facts(round_id: int, scores: list[tuple[int, int]], **values) -> RoundFacts:
    """A round from (par, gross) per hole; net is gross less 1 a hole."""
    holes = [
        HoleFacts(number=i + 1, par=par, gross_score=gross)
        for i, (par, gross) in enumerate(scores)
    ]
    defaults = dict(
        round_id=round_id,
        played_on=DAY,
        golfer_id=round_id * 10,
        team_id=1,
        match_id=1,
        week=1,
        gross_score=sum(g for _, g in scores),
        net_score=sum(g for _, g in scores) - len(scores),
        par=sum(p for p, _ in scores),
        holes=holes,
    )
    return RoundFacts(**{**defaults, **values})


def match(
    match_id: int, week: int, home: float | None, away: float | None, **values
) -> MatchFacts:
    defaults = dict(
        match_id=match_id,
        week=week,
        home_team_id=1,
        away_team_id=2,
        home_score=home,
        away_score=away,
        has_rounds=home is not None,
    )
    facts = {**defaults, **values}
    # Only posted rounds have a date: a forfeit's points have none
    facts.setdefault("played_on", date(2024, 5, week) if facts["has_rounds"] else None)
    return MatchFacts(**facts)


def kinds(planned) -> list[str]:
    return [p.kind for p in planned]


def test_hole_kinds():
    planned = rules.hole_highlights(
        [round_facts(1, [(3, 1), (4, 1), (5, 2), (5, 3), (4, 2), (4, 3), (4, 0)])],
        year=2024,
        flight_id=7,
    )
    assert kinds(planned) == [
        HighlightKind.HOLE_IN_ONE,  # par 3
        HighlightKind.HOLE_IN_ONE,  # par 4: an ace, not an albatross
        HighlightKind.ALBATROSS,
        HighlightKind.EAGLE,
        HighlightKind.EAGLE,
    ]
    assert planned[3].details == {"hole": 4, "par": 5, "gross_score": 3}
    assert planned[3].dedupe_key == "hole:round:1:hole:4"
    assert planned[3].flight_id == 7 and planned[3].golfer_id == 10


def test_completed_weeks_need_every_match():
    matches = [
        match(1, 1, 6, 5),
        match(2, 1, 4, 7),
        match(3, 2, 6, 5),
        match(4, 2, None, None),  # not posted yet
        match(5, 3, 11, 0, has_rounds=False),  # a forfeit
    ]
    assert rules.completed_weeks(matches) == {1, 3}


def test_low_rounds_of_completed_weeks_with_ties():
    rounds = [
        round_facts(1, [(4, 4), (4, 4)]),  # 8
        round_facts(2, [(4, 3), (4, 5)]),  # 8, tied
        round_facts(3, [(4, 5), (4, 5)], net_score=5),  # 10, but lowest net
        round_facts(4, [(4, 3), (4, 3)], week=2, match_id=2),  # week 2 unfinished
    ]
    matches = [match(1, 1, 6, 5), match(2, 2, None, None)]
    planned = rules.low_round_highlights(rounds, matches, year=2024, flight_id=7)
    gross = [p for p in planned if p.kind == HighlightKind.LOW_GROSS_ROUND]
    net = [p for p in planned if p.kind == HighlightKind.LOW_NET_ROUND]
    assert [p.round_id for p in gross] == [1, 2]
    assert gross[0].details == {"gross_score": 8, "par": 8, "tied": 2}
    assert [p.round_id for p in net] == [3]
    assert net[0].dedupe_key == "low-net:flight:7:week:1:round:3"


def test_win_streaks():
    matches = [
        match(1, 1, 7, 4),
        match(2, 2, 6, 5),
        # week 3: a bye, which doesn't end the run
        match(3, 4, 11, 0, has_rounds=False),  # a forfeit win counts
        match(4, 5, 5.5, 5.5),  # a tie ends it
        match(5, 6, 8, 3),
    ]
    planned = rules.streak_highlights(matches, year=2024, flight_id=7)
    assert len(planned) == 1
    streak = planned[0]
    assert streak.team_id == 1
    assert streak.details == {"wins": 3, "first_week": 1, "last_week": 4}
    assert streak.week == 4
    assert streak.occurred_on == date(2024, 5, 2)  # the forfeit has no date
    assert streak.dedupe_key == "streak:flight:7:team:1:from:1"


def test_a_streak_still_going_and_one_too_short():
    matches = [match(i, i, 2, 9) for i in range(1, 5)] + [match(9, 9, 9, 2)]
    planned = rules.streak_highlights(matches, year=2024, flight_id=7)
    assert [(p.team_id, p.details["wins"]) for p in planned] == [(2, 4)]


def test_a_streak_of_forfeits_alone_is_skipped():
    matches = [match(i, i, 11, 0, has_rounds=False) for i in range(1, 4)]
    assert rules.streak_highlights(matches, year=2024, flight_id=7) == []


def test_unplayed_matches_are_no_results():
    matches = [match(1, 1, 7, 4), match(2, 2, 7, 4), match(3, 3, None, None)]
    assert rules.streak_highlights(matches, year=2024, flight_id=7) == []


def test_a_flight_with_no_scores():
    assert (
        rules.flight_highlights([], [match(1, 1, None, None)], year=2024, flight_id=7)
        == []
    )


def test_tournaments_get_hole_highlights_only():
    planned = rules.tournament_highlights(
        [round_facts(1, [(4, 2), (4, 3)], match_id=None, week=None)],
        year=2024,
        tournament_id=3,
    )
    assert kinds(planned) == [HighlightKind.EAGLE]
    assert planned[0].tournament_id == 3 and planned[0].flight_id is None
