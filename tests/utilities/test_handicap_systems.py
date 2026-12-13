import pytest

from app.utilities.apl_handicap_system import APLHandicapSystem
from app.utilities.apl_legacy_handicap_system import APLLegacyHandicapSystem
from app.utilities.handicap_systems import get_handicap_system_for_year


@pytest.mark.parametrize(
    "year, system_type",
    [
        (2000, APLLegacyHandicapSystem),
        (2021, APLLegacyHandicapSystem),
        (2022, APLHandicapSystem),
        (2030, APLHandicapSystem),
    ],
)
def test_get_handicap_system_for_year(year: int, system_type: type):
    # type() rather than isinstance(): APLHandicapSystem subclasses the legacy one
    assert type(get_handicap_system_for_year(year)) is system_type
