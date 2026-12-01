"""Keeps database access in the repository layer (app/database).

Routers, tasks, utilities and models must not query or write the database
themselves. They may only manage the transaction with session.commit(),
session.refresh() and session.rollback(). See AGENTS.md and #301.
"""

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CHECKED_PACKAGES = ["app/routers", "app/tasks", "app/utilities", "app/models"]

# Session methods that read or write data (commit/refresh/rollback are allowed)
DATA_ACCESS_METHODS = {
    "exec",
    "execute",
    "get",
    "add",
    "add_all",
    "delete",
    "flush",
    "merge",
    "query",
    "scalar",
    "scalars",
}
# Query-building helpers that only make sense in the repository layer
QUERY_HELPERS = {"select", "or_", "and_", "desc", "asc", "aliased", "col"}
QUERY_MODULES = {"sqlmodel", "sqlalchemy", "sqlalchemy.orm", "sqlalchemy.future"}


def find_violations(source: str) -> list[str]:
    violations = []
    for node in ast.walk(ast.parse(source)):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "session"
            and node.func.attr in DATA_ACCESS_METHODS
        ):
            violations.append(f"line {node.lineno}: session.{node.func.attr}()")
        if isinstance(node, ast.ImportFrom) and node.module in QUERY_MODULES:
            for alias in node.names:
                if alias.name in QUERY_HELPERS:
                    violations.append(
                        f"line {node.lineno}: imports {alias.name} from {node.module}"
                    )
    return violations


def python_files() -> list[Path]:
    return sorted(
        path for package in CHECKED_PACKAGES for path in (ROOT / package).glob("*.py")
    )


@pytest.mark.parametrize(
    "path", python_files(), ids=lambda p: p.relative_to(ROOT).as_posix()
)
def test_no_database_access_outside_repositories(path: Path):
    violations = find_violations(path.read_text(encoding="utf8"))
    assert violations == [], (
        f"{path.relative_to(ROOT).as_posix()} accesses the database directly; "
        "move it into app/database:\n" + "\n".join(violations)
    )


def test_checked_packages_exist():
    assert len(python_files()) > 20


@pytest.mark.parametrize(
    "source, expected",
    [
        ("session.exec(select(Golfer))", ["session.exec()"]),
        ("session.add(golfer)", ["session.add()"]),
        ("from sqlmodel import Session, select", ["imports select from sqlmodel"]),
        ("session.commit()\nsession.refresh(x)\nsession.rollback()", []),
        ("db_golfers.get_by_id(session, 1)", []),
    ],
)
def test_find_violations(source: str, expected: list[str]):
    assert [v.split(": ", 1)[1] for v in find_violations(source)] == expected
