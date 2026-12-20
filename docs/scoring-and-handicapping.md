# Scoring and handicapping rules

The rules the league uses to score rounds, matches and tournaments, and to keep handicap indexes. The backend is meant to be their only implementation: the frontend sends raw input (golfer and tee ids, dates, gross scores) and shows what the API returns. Moving the remaining frontend copies is tracked in #431.

Each rule lists where it is implemented. When a rule changes, change the code, its tests and this document in the same PR.

Sources:
- [APL Golf League Handicapping](http://aplgolfleague.com/APL_Golf/handicap.html) (last updated 2014)
- [USGA Rules of Handicapping (2020)](https://www.usga.org/handicapping/roh/2020-rules-of-handicapping.html) (RoH), which the league follows except where noted

## Status

| Rule | Backend | Frontend copy still in use (to be removed, #431) |
|---|---|---|
| Playing handicap | `services/handicaps.playing_handicap_on_tee`; `GET /handicaps/playing-handicaps`; computed when match and tournament rounds are posted | `shared/handicap.ts` `computePlayingHandicap` |
| Strokes per hole | `utilities` handicap systems | `shared/handicap.ts` `computeHandicapStrokes` |
| Adjusted gross score | `utilities` handicap systems; qualifying rounds in `services/handicaps.preview_qualifying_round` | `qualifying-round-entry` (`par + 5`) |
| Maximum strokes per hole | `services/scoring.validate_round` | `shared/scorecard/hole-score.ts`; the tournament form uses 1–15 |
| Match points | `services/scoring.compute_match_results`, computed when match rounds are posted; `POST /matches/{id}/preview` | `flight-match-create` `computeTeam*Score` |
| Default tee for a golfer in a match | `services/matches.get_match_scorecard` (`GET /matches/{id}/scorecard`): the division's primary tee on the track, else its secondary tee, matched by division id | `flight-match-create` `getTeeForDivision` (by division name) |
| Hole and match winners for display | `services/matches.with_results` (`MatchData.hole_results`, `winner`, `winner_team_id`) | `match-scorecard-score-line` |
| Tournament team scores | `utilities/tournament_scoring.py`, used by `services/tournaments.get_standings` and the preview | `tournament-scorecard-create`, `tournament-scorecard` |
| Tournament handicaps | `services/tournaments.tournament_playing_handicap`, computed when rounds are posted; `compile_tournament_handicaps` (admin report) | `tournament-scorecard-create` (no allowance) |
| Score differential | `utilities` handicap systems | `qualifying-round-entry` |
| Handicap index | `services/handicaps` | none |

## Handicap systems by year

All league rounds are 9 holes, so every index, course handicap and differential is for 9 holes.

| Rounds played | System | Class |
|---|---|---|
| Before 2022 | APL legacy: pre-2020 USGA Equitable Stroke Control for the hole maximum | `APLLegacyHandicapSystem` |
| 2022 on | APL: WHS net double bogey for the hole maximum | `APLHandicapSystem` |

`app/utilities/handicap_systems.get_handicap_system_for_year` is the only place that picks one. Rounds are scored with the system for the year they were played (decision D7). Both inherit from `WorldHandicapSystem` and override only what differs.

## Playing handicap

A golfer's handicap for a round on a tee:

    playing handicap = round_half_up(index × slope / 113 + (rating − par))

- `index` is the golfer's 9-hole handicap index; `rating`, `slope` and `par` are the 9-hole tee's.
- **Rounding (D2):** round half up, `floor(x + 0.5)`, as JavaScript's `Math.round` does, so 8.5 → 9 and −2.5 → −2. This matches every stored round. Python's `round` (half to even) must not be used.
- **Which index (D3):** the weekly snapshot for the week the round was played. The league updates indexes every Sunday at midnight, and every match in a week uses the same index. **For now** the backend uses the golfer's stored index, as the frontend always has, which is the same when scores are posted in the week they were played. `services/handicaps.handicap_index_for_round` is the only place that picks the index, so the snapshot rule replaces it when the weekly update is reworked.
- **No index (D8):** unchanged for now; see #153. A tournament round plays as scratch (0). A flight match round can't be posted (400), as before: clients no longer send a playing handicap of their own (#438), and the preview shows no handicap for that golfer.
- Tournaments apply an allowance on top; see [Tournament handicaps](#tournament-handicaps).

Example: index 8.4 on a tee with slope 125, rating 35.5 and par 36: 8.4 × 125/113 − 0.5 = 8.79, so 9.

## Handicap strokes per hole

The 9-hole playing handicap is doubled and allocated over the 18-hole stroke indexes (1 = hardest), as WHS allocates an 18-hole course handicap (`compute_hole_handicap_strokes`):

    h = 2 × playing handicap
    strokes = floor(h / 18) + (1 if h mod 18 ≥ stroke index else 0)

For a plus handicap (h < 0), the golfer gives a stroke back (−1) on each hole whose stroke index is greater than 18 + h, the easiest holes.

Example: playing handicap 4 (h = 8) on a front nine with stroke indexes 1, 3, …, 17: one stroke on indexes 1, 3, 5 and 7.

## Adjusted gross score (hole maximum for handicapping)

The most a hole counts for handicap purposes (`compute_hole_adjusted_gross_score`, `compute_hole_maximum_score`):

- **APL (2022 on):** net double bogey, `min(par + 2 + strokes, par + 5)`, with `strokes` as above. Without an established handicap, `par + 5`.
- **Legacy (before 2022):** USGA ESC by 9-hole course handicap: 4 or less, double bogey (`par + 2`); 5–9, 7; 10–14, 8; 15–19, 9; 20 or more, 10. Without an established handicap, 10.

## Maximum strokes per hole (pace of play)

A league rule separate from the handicapping maximum. A hole's gross score must be from 1 to `2 × par + strokes` (`compute_hole_maximum_strokes`); `validate_round` marks any other score invalid.

- **Tournaments (D5):** the same rule, checked when tournament rounds are posted (400 with the failing holes). The tournament entry form still checks 1–15 until adjaunzemis/apl-golf-league-frontend#361.

## Flight match scoring

A flight match is two golfers a side over 9 holes (`services/scoring.validate_match`).

**Team strokes on each hole.** Each team's handicap is the sum of its golfers' playing handicaps. Only the team with the higher handicap gets strokes: the difference, allocated as in [Handicap strokes per hole](#handicap-strokes-per-hole) (`compute_match_team_hole_handicap_strokes`).

**Hole winner.** Team net on a hole = the team's gross (both golfers' scores added) − its team strokes on the hole. The lower team net wins the hole.

**Points** (`compute_match_score`), 11 in all:
- each hole: 1 to the winner, or 0.5 each for a tie;
- total net: 2 to the team with the lower total of its hole team nets, or 1 each for a tie.

**Total net (D1)** adds up the team net on each hole, which is the team gross minus the team strokes. It does **not** add up each golfer's own net score. The two usually agree, but they differ when a nine's stroke indexes aren't all odd or all even, or when a doubled handicap is larger than 18.

**Live totals and blank cards (#434):** `POST /matches/{id}/preview` takes the same body as `POST /matches/rounds` and returns what posting it would give, without saving: each round's computed playing handicap, each hole's strokes, net, maximum and validity, the team result on each hole and, once every score is valid, the points and winner. A gross score of 0 is a hole not yet entered. `GET /matches/{id}/scorecard?track_id=` gives a blank card: each team's golfers (substitutes last) with their default tee, playing handicap and strokes on each hole.

**Match winner:** the team with more points. Equal points is a tie, and ties are allowed. Match responses (`MatchData`) carry the hole results, the winner and the winner's team id (#435). The frontend's scorecard still computes its own (the team with the lower sum of individual net scores), which the golden fixtures show agrees in practice, until adjaunzemis/apl-golf-league-frontend#360.

**Posting (`POST /matches/rounds`)** computes the points from the rounds; the request has no points (#438). Rounds that can't be scored as a match (a team without rounds, or rounds with different numbers of holes) are saved and the match keeps its stored points (D10). A forfeit's points (7–0) are set with `PATCH /matches/{id}` until #469 records forfeits.

Flight standings add up the stored match points (`home_score`, `away_score`).

## Tournament scoring

Formats come from the tournament's flags (`strokeplay`, `bestball`, `scramble`, `shamble`, `individual`):

| Format | Team score on a hole |
|---|---|
| Best ball (`bestball = N`) | The sum of the N lowest scores, gross and net separately; par for the hole is N × par |
| Scramble | One score per hole for the team |
| Sum (default) | All golfers' scores added |
| Individual | Each golfer's own round |

The standings totals are computed by `utilities/tournament_scoring.best_ball_scores` (best ball and scramble) and `individual_scores`. If fewer golfers than N played a hole, all of their scores count.

**Scorecards and live totals (#436):**
- `GET /tournaments/{id}/teams/{team_id}/scorecard` gives a team's blank card. It has a round on each of the division's tees (primary, then secondary) for each golfer, or one for the whole team in a scramble on the first golfer's tees. Tees come from the golfer's division **id**. Each round has the playing handicap computed as for posting, and each hole's strokes and maximum.
- `POST /tournaments/{id}/rounds/preview` takes the body of `POST /tournaments/rounds` and returns, without saving, each round's handicap and hole results. It also gives each team's round on each track (`utilities/tournament_scoring.team_round`): on each hole, best-N sums the N lowest scores (gross and net separately) with par N × par; a scramble counts its one score; otherwise every score counts. A hole has no team score until every round has one; a gross score of 0 is not yet entered.
- `GET /tournaments/{id}/teams/{team_id}/team-rounds` gives the same team rounds from the team's posted rounds (a scramble round counts once, not once per golfer). Its totals agree with the standings.

### Tournament handicaps

The admin report `GET /tournaments/handicaps/{id}` (`compile_tournament_handicaps`):

- The index is the one rounds are played with (D3: for now the stored index).
- Front and back are the playing handicaps on the primary and secondary tees of the golfer's division (by id), as stored on the rounds (D4 below); the tournament course handicap is their sum. The allowance is 0.7 for a shamble and 1.0 otherwise.
- A scramble team's handicap is the sum of its per-tee team handicaps on the first golfer's division tees, as on the scorecard.
- Scramble team handicap (USGA recommendation): the golfers' handicaps sorted from lowest, weighted 25%, 20%, 15% and 10%, rounded half up (D2). A team of 2 counts each golfer twice, and a team of 3 counts the middle golfer twice. A round has at most 4 golfers.
- **Stored on rounds (D4):** each tournament round is 9 holes on one tee, so its playing handicap is per tee: `round_half_up(allowance × course handicap on that tee)`. For a scramble, the team round's playing handicap is the weighting above, applied to the golfers' per-tee playing handicaps. A golfer without an index plays as scratch (0). Posting computes this (`tournament_playing_handicap`); the request carries no playing handicap (#438). The tournament scorer can set a round's handicap by hand with `playing_handicap_override`, which is used and logged (flight matches reject it). The admin report shows the same per-tee values.

## Score differential

For a round's total adjusted gross score (`compute_score_differential`):

    differential = (113 / slope) × (adjusted gross − rating − playing conditions correction)

The result is rounded to the nearest tenth. The playing conditions correction is always 0 in the league.

Example: adjusted gross 42, rating 35.5, slope 125: 113/125 × 6.5 = 5.88, so 5.9.

## Handicap index

The league index (`APLLegacyHandicapSystem.compute_handicap_index`, used by both systems):

| Differentials in the record | Used |
|---|---|
| 1–3 | lowest 1 |
| 4–5 | average of lowest 2 |
| 6–7 | average of lowest 3 |
| 8–9 | average of lowest 4 |
| 10 or more | average of lowest 5 |

The index is 0.96 × that average, **truncated** to a tenth, with a maximum of 30.0.

**Scoring record:** the golfer's most recent individual rounds (`get_rounds_in_scoring_record`), at most 10 for the weekly update. Rounds start January 1 three years before the update (the weekly update) or two years before (the API default). If there are fewer than 2 rounds, the golfer's qualifying scores from that period are added.

**Weekly update** (`services/handicaps.update_golfer_handicaps`): runs for the week ending Sunday at midnight. A golfer's index changes when the recomputed index differs from the stored one, or when a pending round has moved into the active record. The handicapper gets an email report.

## Qualifying scores

A golfer without a league index posts qualifying scores. Once there are two or more, the index is computed from their differentials with the handicap system for the year (D7). Only admins create or delete them (403 otherwise).

- **Qualifying round** (`POST /handicaps/qualifying-score/round`, `preview_qualifying_round`): 9 holes with par and gross score, the tee's 9-hole rating and slope. Each hole counts at most `par + 5` (`compute_qualifying_hole_maximum_score`). The differential is computed from the adjusted total, as above, rounded to the tenth. `POST /handicaps/qualifying-score/preview` returns the same values without saving.
- **Official handicap index** (`POST /handicaps/qualifying-score/official-index`): stored as two qualifying scores, each with a differential of half the official index, in one commit.
- **Dates:** the client sends the day played (`YYYY-MM-DD`). It's stored as midnight Eastern (`utilities/dates.league_midnight`), and `year` is that day's year. `date_updated` is the server's time.
- The old `POST /handicaps/qualifying-score/` still stores a client-computed differential; one that differs from the server's is logged. It's removed in #438.

## Decisions

Recorded in #431 on 2026-12-13. The match winner is the team with more points, and ties are allowed.

| | Decision |
|---|---|
| D1 | Match total net uses team strokes (team gross − team-difference strokes) |
| D2 | Playing handicap rounds half up |
| D3 | Playing handicap uses the weekly index snapshot for the week played. For now: the stored index, until the weekly update is reworked |
| D4 | Tournament rounds store a per-tee playing handicap with the allowance; scramble uses the weighting of per-tee handicaps; no index plays as scratch |
| D5 | Tournaments use the same maximum strokes per hole as flights |
| D6 | The scorecard's 9-index hole-winner formula matches the backend (golden fixtures, #446) |
| D7 | Rounds are scored with the handicap system for the year played |
| D8 | No established index: unchanged for now (#153) |
| D9 | No stored results are changed until the audit (#432) is reviewed |
| D10 | Match rounds that can't be scored as a match keep the stored match points (e.g. a forfeit), until #469 |
