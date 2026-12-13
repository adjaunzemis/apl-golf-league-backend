from collections import defaultdict

from sqlalchemy import Enum as SAEnum
from sqlmodel import SQLModel

import app.api  # noqa: F401  (imports every table model)


def enum_type_names() -> dict[type, set[str]]:
    """The database enum type names used for each Python enum, across all tables."""
    names: dict[type, set[str]] = defaultdict(set)
    for table in SQLModel.metadata.tables.values():
        for column in table.columns:
            if isinstance(column.type, SAEnum) and column.type.enum_class:
                names[column.type.enum_class].add(column.type.name)
    return names


def test_enum_columns_exist():
    assert enum_type_names()


def test_each_enum_has_one_database_type():
    """A Python enum stored under two type names needs every new label added twice (#429)."""
    duplicates = {
        enum.__name__: sorted(names)
        for enum, names in enum_type_names().items()
        if len(names) > 1
    }
    assert duplicates == {}


def test_enum_type_names_end_in_enum():
    names = {name for names in enum_type_names().values() for name in names}
    assert sorted(name for name in names if not name.endswith("_enum")) == []
