"""Picks the league handicap system in effect for a round (#431, D7)."""

from app.utilities.apl_handicap_system import APLHandicapSystem
from app.utilities.apl_legacy_handicap_system import APLLegacyHandicapSystem

# First year of the current APL handicap system (WHS-based maximum hole scores)
APL_HANDICAP_SYSTEM_START_YEAR = 2022


def get_handicap_system_for_year(
    year: int,
) -> APLHandicapSystem | APLLegacyHandicapSystem:
    """The handicap system for rounds played in the given year."""
    if year < APL_HANDICAP_SYSTEM_START_YEAR:
        return APLLegacyHandicapSystem()
    return APLHandicapSystem()
