"""drop the indexes the models don't declare

Revision ID: 85445b30ad4a
Revises: 68f0bb117773
Create Date: 2026-12-08

Production has a plain index on nearly every column, left from the MySQL
conversion. The models declare none, and the tables are small. Primary and
foreign keys, and the indexes behind primary keys, stay.
"""

from typing import Sequence, Union

from alembic import op

revision: str = "85445b30ad4a"
down_revision: Union[str, Sequence[str], None] = "68f0bb117773"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

INDEXES = [
    (
        "idx_24578_ix_course_address",
        "CREATE INDEX idx_24578_ix_course_address ON public.course USING btree (address)",
    ),
    (
        "idx_24578_ix_course_id",
        "CREATE INDEX idx_24578_ix_course_id ON public.course USING btree (id)",
    ),
    (
        "idx_24578_ix_course_name",
        "CREATE INDEX idx_24578_ix_course_name ON public.course USING btree (name)",
    ),
    (
        "idx_24578_ix_course_phone",
        "CREATE INDEX idx_24578_ix_course_phone ON public.course USING btree (phone)",
    ),
    (
        "idx_24578_ix_course_website",
        "CREATE INDEX idx_24578_ix_course_website ON public.course USING btree (website)",
    ),
    (
        "idx_24578_ix_course_year",
        "CREATE INDEX idx_24578_ix_course_year ON public.course USING btree (year)",
    ),
    (
        "idx_24585_ix_division_gender",
        "CREATE INDEX idx_24585_ix_division_gender ON public.division USING btree (gender)",
    ),
    (
        "idx_24585_ix_division_id",
        "CREATE INDEX idx_24585_ix_division_id ON public.division USING btree (id)",
    ),
    (
        "idx_24585_ix_division_name",
        "CREATE INDEX idx_24585_ix_division_name ON public.division USING btree (name)",
    ),
    (
        "idx_24585_ix_division_primary_tee_id",
        "CREATE INDEX idx_24585_ix_division_primary_tee_id ON public.division USING btree (primary_tee_id)",
    ),
    (
        "idx_24585_ix_division_secondary_tee_id",
        "CREATE INDEX idx_24585_ix_division_secondary_tee_id ON public.division USING btree (secondary_tee_id)",
    ),
    (
        "idx_24592_ix_flight_course_id",
        "CREATE INDEX idx_24592_ix_flight_course_id ON public.flight USING btree (course_id)",
    ),
    (
        "idx_24592_ix_flight_id",
        "CREATE INDEX idx_24592_ix_flight_id ON public.flight USING btree (id)",
    ),
    (
        "idx_24592_ix_flight_locked",
        "CREATE INDEX idx_24592_ix_flight_locked ON public.flight USING btree (locked)",
    ),
    (
        "idx_24592_ix_flight_logo_url",
        "CREATE INDEX idx_24592_ix_flight_logo_url ON public.flight USING btree (logo_url)",
    ),
    (
        "idx_24592_ix_flight_name",
        "CREATE INDEX idx_24592_ix_flight_name ON public.flight USING btree (name)",
    ),
    (
        "idx_24592_ix_flight_secretary",
        "CREATE INDEX idx_24592_ix_flight_secretary ON public.flight USING btree (secretary)",
    ),
    (
        "idx_24592_ix_flight_secretary_email",
        "CREATE INDEX idx_24592_ix_flight_secretary_email ON public.flight USING btree (secretary_email)",
    ),
    (
        "idx_24592_ix_flight_secretary_phone",
        "CREATE INDEX idx_24592_ix_flight_secretary_phone ON public.flight USING btree (secretary_phone)",
    ),
    (
        "idx_24592_ix_flight_signup_start_date",
        "CREATE INDEX idx_24592_ix_flight_signup_start_date ON public.flight USING btree (signup_start_date)",
    ),
    (
        "idx_24592_ix_flight_signup_stop_date",
        "CREATE INDEX idx_24592_ix_flight_signup_stop_date ON public.flight USING btree (signup_stop_date)",
    ),
    (
        "idx_24592_ix_flight_start_date",
        "CREATE INDEX idx_24592_ix_flight_start_date ON public.flight USING btree (start_date)",
    ),
    (
        "idx_24592_ix_flight_weeks",
        "CREATE INDEX idx_24592_ix_flight_weeks ON public.flight USING btree (weeks)",
    ),
    (
        "idx_24592_ix_flight_year",
        "CREATE INDEX idx_24592_ix_flight_year ON public.flight USING btree (year)",
    ),
    (
        "idx_24598_ix_flightdivisionlink_division_id",
        "CREATE INDEX idx_24598_ix_flightdivisionlink_division_id ON public.flightdivisionlink USING btree (division_id)",
    ),
    (
        "idx_24598_ix_flightdivisionlink_flight_id",
        "CREATE INDEX idx_24598_ix_flightdivisionlink_flight_id ON public.flightdivisionlink USING btree (flight_id)",
    ),
    (
        "idx_24601_ix_flightteamlink_flight_id",
        "CREATE INDEX idx_24601_ix_flightteamlink_flight_id ON public.flightteamlink USING btree (flight_id)",
    ),
    (
        "idx_24601_ix_flightteamlink_team_id",
        "CREATE INDEX idx_24601_ix_flightteamlink_team_id ON public.flightteamlink USING btree (team_id)",
    ),
    (
        "idx_24605_ix_golfer_affiliation",
        "CREATE INDEX idx_24605_ix_golfer_affiliation ON public.golfer USING btree (affiliation)",
    ),
    (
        "idx_24605_ix_golfer_email",
        "CREATE INDEX idx_24605_ix_golfer_email ON public.golfer USING btree (email)",
    ),
    (
        "idx_24605_ix_golfer_handicap_index",
        "CREATE INDEX idx_24605_ix_golfer_handicap_index ON public.golfer USING btree (handicap_index)",
    ),
    (
        "idx_24605_ix_golfer_handicap_index_updated",
        "CREATE INDEX idx_24605_ix_golfer_handicap_index_updated ON public.golfer USING btree (handicap_index_updated)",
    ),
    (
        "idx_24605_ix_golfer_id",
        "CREATE INDEX idx_24605_ix_golfer_id ON public.golfer USING btree (id)",
    ),
    (
        "idx_24605_ix_golfer_name",
        "CREATE INDEX idx_24605_ix_golfer_name ON public.golfer USING btree (name)",
    ),
    (
        "idx_24605_ix_golfer_phone",
        "CREATE INDEX idx_24605_ix_golfer_phone ON public.golfer USING btree (phone)",
    ),
    (
        "ix_handicapindex_date_posted",
        "CREATE INDEX ix_handicapindex_date_posted ON public.handicapindex USING btree (date_posted)",
    ),
    (
        "ix_handicapindex_golfer_id",
        "CREATE INDEX ix_handicapindex_golfer_id ON public.handicapindex USING btree (golfer_id)",
    ),
    (
        "ix_handicapindex_handicap_index",
        "CREATE INDEX ix_handicapindex_handicap_index ON public.handicapindex USING btree (handicap_index)",
    ),
    (
        "ix_handicapindex_id",
        "CREATE INDEX ix_handicapindex_id ON public.handicapindex USING btree (id)",
    ),
    (
        "ix_handicapindex_round_id",
        "CREATE INDEX ix_handicapindex_round_id ON public.handicapindex USING btree (round_id)",
    ),
    (
        "ix_handicapindex_round_number",
        "CREATE INDEX ix_handicapindex_round_number ON public.handicapindex USING btree (round_number)",
    ),
    (
        "idx_24612_ix_hole_id",
        "CREATE INDEX idx_24612_ix_hole_id ON public.hole USING btree (id)",
    ),
    (
        "idx_24612_ix_hole_number",
        "CREATE INDEX idx_24612_ix_hole_number ON public.hole USING btree (number)",
    ),
    (
        "idx_24612_ix_hole_par",
        "CREATE INDEX idx_24612_ix_hole_par ON public.hole USING btree (par)",
    ),
    (
        "idx_24612_ix_hole_stroke_index",
        "CREATE INDEX idx_24612_ix_hole_stroke_index ON public.hole USING btree (stroke_index)",
    ),
    (
        "idx_24612_ix_hole_tee_id",
        "CREATE INDEX idx_24612_ix_hole_tee_id ON public.hole USING btree (tee_id)",
    ),
    (
        "idx_24612_ix_hole_yardage",
        "CREATE INDEX idx_24612_ix_hole_yardage ON public.hole USING btree (yardage)",
    ),
    (
        "idx_24617_ix_holeresult_adjusted_gross_score",
        "CREATE INDEX idx_24617_ix_holeresult_adjusted_gross_score ON public.holeresult USING btree (adjusted_gross_score)",
    ),
    (
        "idx_24617_ix_holeresult_gross_score",
        "CREATE INDEX idx_24617_ix_holeresult_gross_score ON public.holeresult USING btree (gross_score)",
    ),
    (
        "idx_24617_ix_holeresult_handicap_strokes",
        "CREATE INDEX idx_24617_ix_holeresult_handicap_strokes ON public.holeresult USING btree (handicap_strokes)",
    ),
    (
        "idx_24617_ix_holeresult_hole_id",
        "CREATE INDEX idx_24617_ix_holeresult_hole_id ON public.holeresult USING btree (hole_id)",
    ),
    (
        "idx_24617_ix_holeresult_id",
        "CREATE INDEX idx_24617_ix_holeresult_id ON public.holeresult USING btree (id)",
    ),
    (
        "idx_24617_ix_holeresult_net_score",
        "CREATE INDEX idx_24617_ix_holeresult_net_score ON public.holeresult USING btree (net_score)",
    ),
    (
        "idx_24617_ix_holeresult_round_id",
        "CREATE INDEX idx_24617_ix_holeresult_round_id ON public.holeresult USING btree (round_id)",
    ),
    (
        "idx_24622_ix_leaguedues_amount",
        "CREATE INDEX idx_24622_ix_leaguedues_amount ON public.leaguedues USING btree (amount)",
    ),
    (
        "idx_24622_ix_leaguedues_id",
        "CREATE INDEX idx_24622_ix_leaguedues_id ON public.leaguedues USING btree (id)",
    ),
    (
        "idx_24622_ix_leaguedues_type",
        "CREATE INDEX idx_24622_ix_leaguedues_type ON public.leaguedues USING btree (type)",
    ),
    (
        "idx_24622_ix_leaguedues_year",
        "CREATE INDEX idx_24622_ix_leaguedues_year ON public.leaguedues USING btree (year)",
    ),
    (
        "idx_24627_ix_leagueduespayment_amount_due",
        "CREATE INDEX idx_24627_ix_leagueduespayment_amount_due ON public.leagueduespayment USING btree (amount_due)",
    ),
    (
        "idx_24627_ix_leagueduespayment_amount_paid",
        "CREATE INDEX idx_24627_ix_leagueduespayment_amount_paid ON public.leagueduespayment USING btree (amount_paid)",
    ),
    (
        "idx_24627_ix_leagueduespayment_confirmation",
        "CREATE INDEX idx_24627_ix_leagueduespayment_confirmation ON public.leagueduespayment USING btree (comment)",
    ),
    (
        "idx_24627_ix_leagueduespayment_golfer_id",
        "CREATE INDEX idx_24627_ix_leagueduespayment_golfer_id ON public.leagueduespayment USING btree (golfer_id)",
    ),
    (
        "idx_24627_ix_leagueduespayment_id",
        "CREATE INDEX idx_24627_ix_leagueduespayment_id ON public.leagueduespayment USING btree (id)",
    ),
    (
        "idx_24627_ix_leagueduespayment_is_paid",
        "CREATE INDEX idx_24627_ix_leagueduespayment_is_paid ON public.leagueduespayment USING btree (is_paid)",
    ),
    (
        "idx_24627_ix_leagueduespayment_linked_payment_id",
        "CREATE INDEX idx_24627_ix_leagueduespayment_linked_payment_id ON public.leagueduespayment USING btree (linked_payment_id)",
    ),
    (
        "idx_24627_ix_leagueduespayment_method",
        "CREATE INDEX idx_24627_ix_leagueduespayment_method ON public.leagueduespayment USING btree (method)",
    ),
    (
        "idx_24627_ix_leagueduespayment_type",
        "CREATE INDEX idx_24627_ix_leagueduespayment_type ON public.leagueduespayment USING btree (type)",
    ),
    (
        "idx_24627_ix_leagueduespayment_year",
        "CREATE INDEX idx_24627_ix_leagueduespayment_year ON public.leagueduespayment USING btree (year)",
    ),
    (
        "idx_24634_ix_match_away_score",
        "CREATE INDEX idx_24634_ix_match_away_score ON public.match USING btree (away_score)",
    ),
    (
        "idx_24634_ix_match_away_team_id",
        "CREATE INDEX idx_24634_ix_match_away_team_id ON public.match USING btree (away_team_id)",
    ),
    (
        "idx_24634_ix_match_flight_id",
        "CREATE INDEX idx_24634_ix_match_flight_id ON public.match USING btree (flight_id)",
    ),
    (
        "idx_24634_ix_match_home_score",
        "CREATE INDEX idx_24634_ix_match_home_score ON public.match USING btree (home_score)",
    ),
    (
        "idx_24634_ix_match_home_team_id",
        "CREATE INDEX idx_24634_ix_match_home_team_id ON public.match USING btree (home_team_id)",
    ),
    (
        "idx_24634_ix_match_id",
        "CREATE INDEX idx_24634_ix_match_id ON public.match USING btree (id)",
    ),
    (
        "idx_24634_ix_match_week",
        "CREATE INDEX idx_24634_ix_match_week ON public.match USING btree (week)",
    ),
    (
        "idx_24638_ix_matchroundlink_match_id",
        "CREATE INDEX idx_24638_ix_matchroundlink_match_id ON public.matchroundlink USING btree (match_id)",
    ),
    (
        "idx_24638_ix_matchroundlink_round_id",
        "CREATE INDEX idx_24638_ix_matchroundlink_round_id ON public.matchroundlink USING btree (round_id)",
    ),
    (
        "idx_24642_ix_officer_committee",
        "CREATE INDEX idx_24642_ix_officer_committee ON public.officer USING btree (committee)",
    ),
    (
        "idx_24642_ix_officer_email",
        "CREATE INDEX idx_24642_ix_officer_email ON public.officer USING btree (email)",
    ),
    (
        "idx_24642_ix_officer_id",
        "CREATE INDEX idx_24642_ix_officer_id ON public.officer USING btree (id)",
    ),
    (
        "idx_24642_ix_officer_name",
        "CREATE INDEX idx_24642_ix_officer_name ON public.officer USING btree (name)",
    ),
    (
        "idx_24642_ix_officer_phone",
        "CREATE INDEX idx_24642_ix_officer_phone ON public.officer USING btree (phone)",
    ),
    (
        "idx_24642_ix_officer_role",
        "CREATE INDEX idx_24642_ix_officer_role ON public.officer USING btree (role)",
    ),
    (
        "idx_24642_ix_officer_year",
        "CREATE INDEX idx_24642_ix_officer_year ON public.officer USING btree (year)",
    ),
    (
        "idx_24649_ix_qualifyingscore_adjusted_gross_score",
        "CREATE INDEX idx_24649_ix_qualifyingscore_adjusted_gross_score ON public.qualifyingscore USING btree (adjusted_gross_score)",
    ),
    (
        "idx_24649_ix_qualifyingscore_comment",
        "CREATE INDEX idx_24649_ix_qualifyingscore_comment ON public.qualifyingscore USING btree (comment)",
    ),
    (
        "idx_24649_ix_qualifyingscore_course_name",
        "CREATE INDEX idx_24649_ix_qualifyingscore_course_name ON public.qualifyingscore USING btree (course_name)",
    ),
    (
        "idx_24649_ix_qualifyingscore_date_played",
        "CREATE INDEX idx_24649_ix_qualifyingscore_date_played ON public.qualifyingscore USING btree (date_played)",
    ),
    (
        "idx_24649_ix_qualifyingscore_date_updated",
        "CREATE INDEX idx_24649_ix_qualifyingscore_date_updated ON public.qualifyingscore USING btree (date_updated)",
    ),
    (
        "idx_24649_ix_qualifyingscore_golfer_id",
        "CREATE INDEX idx_24649_ix_qualifyingscore_golfer_id ON public.qualifyingscore USING btree (golfer_id)",
    ),
    (
        "idx_24649_ix_qualifyingscore_gross_score",
        "CREATE INDEX idx_24649_ix_qualifyingscore_gross_score ON public.qualifyingscore USING btree (gross_score)",
    ),
    (
        "idx_24649_ix_qualifyingscore_id",
        "CREATE INDEX idx_24649_ix_qualifyingscore_id ON public.qualifyingscore USING btree (id)",
    ),
    (
        "idx_24649_ix_qualifyingscore_score_differential",
        "CREATE INDEX idx_24649_ix_qualifyingscore_score_differential ON public.qualifyingscore USING btree (score_differential)",
    ),
    (
        "idx_24649_ix_qualifyingscore_tee_gender",
        "CREATE INDEX idx_24649_ix_qualifyingscore_tee_gender ON public.qualifyingscore USING btree (tee_gender)",
    ),
    (
        "idx_24649_ix_qualifyingscore_tee_name",
        "CREATE INDEX idx_24649_ix_qualifyingscore_tee_name ON public.qualifyingscore USING btree (tee_name)",
    ),
    (
        "idx_24649_ix_qualifyingscore_tee_par",
        "CREATE INDEX idx_24649_ix_qualifyingscore_tee_par ON public.qualifyingscore USING btree (tee_par)",
    ),
    (
        "idx_24649_ix_qualifyingscore_tee_rating",
        "CREATE INDEX idx_24649_ix_qualifyingscore_tee_rating ON public.qualifyingscore USING btree (tee_rating)",
    ),
    (
        "idx_24649_ix_qualifyingscore_tee_slope",
        "CREATE INDEX idx_24649_ix_qualifyingscore_tee_slope ON public.qualifyingscore USING btree (tee_slope)",
    ),
    (
        "idx_24649_ix_qualifyingscore_track_name",
        "CREATE INDEX idx_24649_ix_qualifyingscore_track_name ON public.qualifyingscore USING btree (track_name)",
    ),
    (
        "idx_24649_ix_qualifyingscore_type",
        "CREATE INDEX idx_24649_ix_qualifyingscore_type ON public.qualifyingscore USING btree (type)",
    ),
    (
        "idx_24649_ix_qualifyingscore_year",
        "CREATE INDEX idx_24649_ix_qualifyingscore_year ON public.qualifyingscore USING btree (year)",
    ),
    (
        "idx_24656_ix_round_date_played",
        "CREATE INDEX idx_24656_ix_round_date_played ON public.round USING btree (date_played)",
    ),
    (
        "idx_24656_ix_round_date_updated",
        "CREATE INDEX idx_24656_ix_round_date_updated ON public.round USING btree (date_updated)",
    ),
    (
        "idx_24656_ix_round_id",
        "CREATE INDEX idx_24656_ix_round_id ON public.round USING btree (id)",
    ),
    (
        "idx_24656_ix_round_scoring_type",
        "CREATE INDEX idx_24656_ix_round_scoring_type ON public.round USING btree (scoring_type)",
    ),
    (
        "idx_24656_ix_round_tee_id",
        "CREATE INDEX idx_24656_ix_round_tee_id ON public.round USING btree (tee_id)",
    ),
    (
        "idx_24656_ix_round_type",
        "CREATE INDEX idx_24656_ix_round_type ON public.round USING btree (type)",
    ),
    (
        "idx_24662_ix_roundgolferlink_golfer_id",
        "CREATE INDEX idx_24662_ix_roundgolferlink_golfer_id ON public.roundgolferlink USING btree (golfer_id)",
    ),
    (
        "idx_24662_ix_roundgolferlink_playing_handicap",
        "CREATE INDEX idx_24662_ix_roundgolferlink_playing_handicap ON public.roundgolferlink USING btree (playing_handicap)",
    ),
    (
        "idx_24662_ix_roundgolferlink_round_id",
        "CREATE INDEX idx_24662_ix_roundgolferlink_round_id ON public.roundgolferlink USING btree (round_id)",
    ),
    (
        "idx_24666_ix_team_id",
        "CREATE INDEX idx_24666_ix_team_id ON public.team USING btree (id)",
    ),
    (
        "idx_24666_ix_team_name",
        "CREATE INDEX idx_24666_ix_team_name ON public.team USING btree (name)",
    ),
    (
        "idx_24670_ix_teamgolferlink_division_id",
        "CREATE INDEX idx_24670_ix_teamgolferlink_division_id ON public.teamgolferlink USING btree (division_id)",
    ),
    (
        "idx_24670_ix_teamgolferlink_golfer_id",
        "CREATE INDEX idx_24670_ix_teamgolferlink_golfer_id ON public.teamgolferlink USING btree (golfer_id)",
    ),
    (
        "idx_24670_ix_teamgolferlink_role",
        "CREATE INDEX idx_24670_ix_teamgolferlink_role ON public.teamgolferlink USING btree (role)",
    ),
    (
        "idx_24670_ix_teamgolferlink_team_id",
        "CREATE INDEX idx_24670_ix_teamgolferlink_team_id ON public.teamgolferlink USING btree (team_id)",
    ),
    (
        "idx_24674_ix_tee_color",
        "CREATE INDEX idx_24674_ix_tee_color ON public.tee USING btree (color)",
    ),
    (
        "idx_24674_ix_tee_gender",
        "CREATE INDEX idx_24674_ix_tee_gender ON public.tee USING btree (gender)",
    ),
    (
        "idx_24674_ix_tee_id",
        "CREATE INDEX idx_24674_ix_tee_id ON public.tee USING btree (id)",
    ),
    (
        "idx_24674_ix_tee_name",
        "CREATE INDEX idx_24674_ix_tee_name ON public.tee USING btree (name)",
    ),
    (
        "idx_24674_ix_tee_rating",
        "CREATE INDEX idx_24674_ix_tee_rating ON public.tee USING btree (rating)",
    ),
    (
        "idx_24674_ix_tee_slope",
        "CREATE INDEX idx_24674_ix_tee_slope ON public.tee USING btree (slope)",
    ),
    (
        "idx_24674_ix_tee_track_id",
        "CREATE INDEX idx_24674_ix_tee_track_id ON public.tee USING btree (track_id)",
    ),
    (
        "idx_24681_ix_tournament_bestball",
        "CREATE INDEX idx_24681_ix_tournament_bestball ON public.tournament USING btree (bestball)",
    ),
    (
        "idx_24681_ix_tournament_chachacha",
        "CREATE INDEX idx_24681_ix_tournament_chachacha ON public.tournament USING btree (chachacha)",
    ),
    (
        "idx_24681_ix_tournament_course_id",
        "CREATE INDEX idx_24681_ix_tournament_course_id ON public.tournament USING btree (course_id)",
    ),
    (
        "idx_24681_ix_tournament_date",
        "CREATE INDEX idx_24681_ix_tournament_date ON public.tournament USING btree (date)",
    ),
    (
        "idx_24681_ix_tournament_id",
        "CREATE INDEX idx_24681_ix_tournament_id ON public.tournament USING btree (id)",
    ),
    (
        "idx_24681_ix_tournament_individual",
        "CREATE INDEX idx_24681_ix_tournament_individual ON public.tournament USING btree (individual)",
    ),
    (
        "idx_24681_ix_tournament_locked",
        "CREATE INDEX idx_24681_ix_tournament_locked ON public.tournament USING btree (locked)",
    ),
    (
        "idx_24681_ix_tournament_logo_url",
        "CREATE INDEX idx_24681_ix_tournament_logo_url ON public.tournament USING btree (logo_url)",
    ),
    (
        "idx_24681_ix_tournament_members_entry_fee",
        "CREATE INDEX idx_24681_ix_tournament_members_entry_fee ON public.tournament USING btree (members_entry_fee)",
    ),
    (
        "idx_24681_ix_tournament_name",
        "CREATE INDEX idx_24681_ix_tournament_name ON public.tournament USING btree (name)",
    ),
    (
        "idx_24681_ix_tournament_non_members_entry_fee",
        "CREATE INDEX idx_24681_ix_tournament_non_members_entry_fee ON public.tournament USING btree (non_members_entry_fee)",
    ),
    (
        "idx_24681_ix_tournament_ryder_cup",
        "CREATE INDEX idx_24681_ix_tournament_ryder_cup ON public.tournament USING btree (ryder_cup)",
    ),
    (
        "idx_24681_ix_tournament_scramble",
        "CREATE INDEX idx_24681_ix_tournament_scramble ON public.tournament USING btree (scramble)",
    ),
    (
        "idx_24681_ix_tournament_secretary",
        "CREATE INDEX idx_24681_ix_tournament_secretary ON public.tournament USING btree (secretary)",
    ),
    (
        "idx_24681_ix_tournament_secretary_email",
        "CREATE INDEX idx_24681_ix_tournament_secretary_email ON public.tournament USING btree (secretary_email)",
    ),
    (
        "idx_24681_ix_tournament_secretary_phone",
        "CREATE INDEX idx_24681_ix_tournament_secretary_phone ON public.tournament USING btree (secretary_phone)",
    ),
    (
        "idx_24681_ix_tournament_shotgun",
        "CREATE INDEX idx_24681_ix_tournament_shotgun ON public.tournament USING btree (shotgun)",
    ),
    (
        "idx_24681_ix_tournament_signup_start_date",
        "CREATE INDEX idx_24681_ix_tournament_signup_start_date ON public.tournament USING btree (signup_start_date)",
    ),
    (
        "idx_24681_ix_tournament_signup_stop_date",
        "CREATE INDEX idx_24681_ix_tournament_signup_stop_date ON public.tournament USING btree (signup_stop_date)",
    ),
    (
        "idx_24681_ix_tournament_strokeplay",
        "CREATE INDEX idx_24681_ix_tournament_strokeplay ON public.tournament USING btree (strokeplay)",
    ),
    (
        "idx_24681_ix_tournament_year",
        "CREATE INDEX idx_24681_ix_tournament_year ON public.tournament USING btree (year)",
    ),
    (
        "idx_24687_ix_tournamentdivisionlink_division_id",
        "CREATE INDEX idx_24687_ix_tournamentdivisionlink_division_id ON public.tournamentdivisionlink USING btree (division_id)",
    ),
    (
        "idx_24687_ix_tournamentdivisionlink_tournament_id",
        "CREATE INDEX idx_24687_ix_tournamentdivisionlink_tournament_id ON public.tournamentdivisionlink USING btree (tournament_id)",
    ),
    (
        "idx_24691_ix_tournamententryfeepayment_amount_due",
        "CREATE INDEX idx_24691_ix_tournamententryfeepayment_amount_due ON public.tournamententryfeepayment USING btree (amount_due)",
    ),
    (
        "idx_24691_ix_tournamententryfeepayment_amount_paid",
        "CREATE INDEX idx_24691_ix_tournamententryfeepayment_amount_paid ON public.tournamententryfeepayment USING btree (amount_paid)",
    ),
    (
        "idx_24691_ix_tournamententryfeepayment_confirmation",
        "CREATE INDEX idx_24691_ix_tournamententryfeepayment_confirmation ON public.tournamententryfeepayment USING btree (comment)",
    ),
    (
        "idx_24691_ix_tournamententryfeepayment_golfer_id",
        "CREATE INDEX idx_24691_ix_tournamententryfeepayment_golfer_id ON public.tournamententryfeepayment USING btree (golfer_id)",
    ),
    (
        "idx_24691_ix_tournamententryfeepayment_id",
        "CREATE INDEX idx_24691_ix_tournamententryfeepayment_id ON public.tournamententryfeepayment USING btree (id)",
    ),
    (
        "idx_24691_ix_tournamententryfeepayment_is_paid",
        "CREATE INDEX idx_24691_ix_tournamententryfeepayment_is_paid ON public.tournamententryfeepayment USING btree (is_paid)",
    ),
    (
        "idx_24691_ix_tournamententryfeepayment_linked_payment_id",
        "CREATE INDEX idx_24691_ix_tournamententryfeepayment_linked_payment_id ON public.tournamententryfeepayment USING btree (linked_payment_id)",
    ),
    (
        "idx_24691_ix_tournamententryfeepayment_method",
        "CREATE INDEX idx_24691_ix_tournamententryfeepayment_method ON public.tournamententryfeepayment USING btree (method)",
    ),
    (
        "idx_24691_ix_tournamententryfeepayment_tournament_id",
        "CREATE INDEX idx_24691_ix_tournamententryfeepayment_tournament_id ON public.tournamententryfeepayment USING btree (tournament_id)",
    ),
    (
        "idx_24691_ix_tournamententryfeepayment_type",
        "CREATE INDEX idx_24691_ix_tournamententryfeepayment_type ON public.tournamententryfeepayment USING btree (type)",
    ),
    (
        "idx_24691_ix_tournamententryfeepayment_year",
        "CREATE INDEX idx_24691_ix_tournamententryfeepayment_year ON public.tournamententryfeepayment USING btree (year)",
    ),
    (
        "idx_24697_ix_tournamentroundlink_round_id",
        "CREATE INDEX idx_24697_ix_tournamentroundlink_round_id ON public.tournamentroundlink USING btree (round_id)",
    ),
    (
        "idx_24697_ix_tournamentroundlink_tournament_id",
        "CREATE INDEX idx_24697_ix_tournamentroundlink_tournament_id ON public.tournamentroundlink USING btree (tournament_id)",
    ),
    (
        "idx_24700_ix_tournamentteamlink_team_id",
        "CREATE INDEX idx_24700_ix_tournamentteamlink_team_id ON public.tournamentteamlink USING btree (team_id)",
    ),
    (
        "idx_24700_ix_tournamentteamlink_tournament_id",
        "CREATE INDEX idx_24700_ix_tournamentteamlink_tournament_id ON public.tournamentteamlink USING btree (tournament_id)",
    ),
    (
        "idx_24704_ix_track_course_id",
        "CREATE INDEX idx_24704_ix_track_course_id ON public.track USING btree (course_id)",
    ),
    (
        "idx_24704_ix_track_id",
        "CREATE INDEX idx_24704_ix_track_id ON public.track USING btree (id)",
    ),
    (
        "idx_24704_ix_track_name",
        "CREATE INDEX idx_24704_ix_track_name ON public.track USING btree (name)",
    ),
    (
        "idx_24709_ix_user_disabled",
        'CREATE INDEX idx_24709_ix_user_disabled ON public."user" USING btree (disabled)',
    ),
    (
        "idx_24709_ix_user_email",
        'CREATE INDEX idx_24709_ix_user_email ON public."user" USING btree (email)',
    ),
    (
        "idx_24709_ix_user_hashed_password",
        'CREATE INDEX idx_24709_ix_user_hashed_password ON public."user" USING btree (hashed_password)',
    ),
    (
        "idx_24709_ix_user_id",
        'CREATE INDEX idx_24709_ix_user_id ON public."user" USING btree (id)',
    ),
    (
        "idx_24709_ix_user_name",
        'CREATE INDEX idx_24709_ix_user_name ON public."user" USING btree (name)',
    ),
    (
        "idx_24709_ix_user_username",
        'CREATE INDEX idx_24709_ix_user_username ON public."user" USING btree (username)',
    ),
]


def upgrade() -> None:
    for name, _ in INDEXES:
        op.execute(f"DROP INDEX {name}")


def downgrade() -> None:
    for _, definition in INDEXES:
        op.execute(definition)
