"""store enum columns as native PostgreSQL enums

Revision ID: 6af304289538
Revises: 85445b30ad4a
Create Date: 2026-12-08

The models map these columns to PostgreSQL enum types; production stores them
as text. Every stored value was checked on 2026-12-08 to be a label of its
enum (or NULL). Types that already exist (production has most of them, unused)
are reused; their labels match the models.
"""

from typing import Sequence, Union

from alembic import op

revision: str = "6af304289538"
down_revision: Union[str, Sequence[str], None] = "85445b30ad4a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ENUMS = {
    "committee_enum": [
        "LEAGUE",
        "EXECUTIVE",
        "RULES",
        "TOURNAMENT",
        "BANQUET_AND_AWARDS",
        "PUBLICITY",
        "PLANNING",
    ],
    "flight_free_agent_cadence_enum": ["WEEKLY", "BIWEEKLY", "MONTHLY", "OCCASIONALLY"],
    "golfer_affiliation_enum": [
        "APL_EMPLOYEE",
        "APL_RETIREE",
        "APL_FAMILY",
        "NON_APL_EMPLOYEE",
    ],
    "league_dues_type_enum": ["FLIGHT_DUES", "TOURNAMENT_ONLY_DUES"],
    "leagueduestype": ["FLIGHT_DUES", "TOURNAMENT_ONLY_DUES"],
    "payment_method_enum": ["CASH_OR_CHECK", "PAYPAL", "EXEMPT", "LINKED"],
    "qualifying_score_type_enum": ["QUALIFYING_ROUND", "OFFICIAL_HANDICAP_INDEX"],
    "round_type_enum": ["QUALIFYING", "FLIGHT", "PLAYOFF", "TOURNAMENT"],
    "scoring_type_enum": ["INDIVIDUAL", "GROUP"],
    "team_role_enum": ["CAPTAIN", "PLAYER", "SUBSTITUTE"],
    "tee_gender_enum": ["MENS", "LADIES"],
    "teegender": ["MENS", "LADIES"],
    "tournament_entry_fee_type_enum": ["MEMBER_FEE", "NON_MEMBER_FEE"],
}

# (table, column, enum type, type before this migration)
ENUM_COLUMNS = [
    ("division", "gender", "teegender", "VARCHAR(255)"),
    ("flightfreeagent", "cadence", "flight_free_agent_cadence_enum", "VARCHAR"),
    ("golfer", "affiliation", "golfer_affiliation_enum", "VARCHAR(255)"),
    ("leaguedues", "type", "league_dues_type_enum", "VARCHAR(255)"),
    ("leagueduespayment", "method", "payment_method_enum", "VARCHAR(255)"),
    ("leagueduespayment", "type", "leagueduestype", "VARCHAR(255)"),
    ("officer", "committee", "committee_enum", "VARCHAR(255)"),
    ("qualifyingscore", "tee_gender", "teegender", "VARCHAR(255)"),
    ("qualifyingscore", "type", "qualifying_score_type_enum", "VARCHAR(255)"),
    ("round", "scoring_type", "scoring_type_enum", "VARCHAR(255)"),
    ("round", "type", "round_type_enum", "VARCHAR(255)"),
    ("teamgolferlink", "role", "team_role_enum", "VARCHAR(255)"),
    ("tee", "gender", "tee_gender_enum", "VARCHAR(255)"),
    ("tournamententryfeepayment", "method", "payment_method_enum", "VARCHAR(255)"),
    (
        "tournamententryfeepayment",
        "type",
        "tournament_entry_fee_type_enum",
        "VARCHAR(255)",
    ),
]


def upgrade() -> None:
    for name, labels in ENUMS.items():
        values = ", ".join(f"'{label}'" for label in labels)
        op.execute(
            f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = '{name}')"
            f" THEN CREATE TYPE {name} AS ENUM ({values}); END IF; END $$"
        )
    for table, column, enum, _ in ENUM_COLUMNS:
        op.execute(
            f'ALTER TABLE "{table}" ALTER COLUMN "{column}"'
            f' TYPE {enum} USING "{column}"::text::{enum}'
        )


def downgrade() -> None:
    for table, column, _, before in ENUM_COLUMNS:
        op.execute(
            f'ALTER TABLE "{table}" ALTER COLUMN "{column}"'
            f' TYPE {before} USING "{column}"::text'
        )
    for name in ENUMS:
        op.execute(f"DROP TYPE IF EXISTS {name}")
