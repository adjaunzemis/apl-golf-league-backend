"""Division rules shared by flights and tournaments."""

from collections.abc import Iterable

from sqlmodel import Session

from app.database import divisions as db_divisions
from app.exceptions import NotFoundError, ValidationError
from app.models.division import DivisionCreate


def check_ids_belong_to(
    session: Session,
    divisions: Iterable[DivisionCreate],
    own_division_ids: set[int],
    owner: str,
) -> None:
    """Each division id must name one of the owner's divisions: the upsert would
    otherwise change another flight's or tournament's division and link it to
    this one too (#413). New divisions (no id) are fine.

    Raises NotFoundError if a division doesn't exist, ValidationError if it
    belongs elsewhere. `owner` names the flight or tournament in the message.
    """
    for division in divisions:
        if division.id is None or division.id in own_division_ids:
            continue
        if db_divisions.get_division(session, division.id) is None:
            raise NotFoundError(f"Division (id={division.id}) not found")
        raise ValidationError(f"Division (id={division.id}) belongs to another {owner}")
