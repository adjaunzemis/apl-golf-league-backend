"""Architecture checks.

Keeps database access in the repository layer (app/database).

Routers, services, utilities and models must not query or write the
database themselves. They may only manage the transaction with session.commit(),
session.refresh() and session.rollback(). See AGENTS.md and #301.

Keeps blocking database work off the event loop. See #325.
"""

import ast
import inspect
import textwrap
from pathlib import Path
from typing import get_args, get_origin

import pytest
from fastapi.routing import APIRoute

from app.api import app

ROOT = Path(__file__).resolve().parents[1]
CHECKED_PACKAGES = [
    "app/routers",
    "app/services",
    "app/utilities",
    "app/models",
    "app/integrations",
]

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


def imported_modules(source: str) -> set[str]:
    modules = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
    return modules


# Services, and the outside-service clients they call (#505)
SERVICE_FILES = sorted(
    path
    for package in ("app/services", "app/integrations")
    for path in (ROOT / package).glob("*.py")
)


@pytest.mark.parametrize(
    "path", SERVICE_FILES, ids=lambda p: p.relative_to(ROOT).as_posix()
)
def test_services_are_independent_of_fastapi(path: Path):
    """Services raise app.exceptions errors, not HTTPException (#302)."""
    web_modules = {
        module
        for module in imported_modules(path.read_text(encoding="utf8"))
        if module.split(".")[0] in {"fastapi", "starlette"}
    }
    assert web_modules == set(), (
        f"{path.relative_to(ROOT).as_posix()} imports {sorted(web_modules)}"
    )


def test_imported_modules():
    source = "import fastapi\nfrom fastapi.exceptions import HTTPException\nimport re"
    assert imported_modules(source) == {"fastapi", "fastapi.exceptions", "re"}


# --- Event loop (#325) -----------------------------------------------------------
# The database session is synchronous. FastAPI runs plain `def` endpoints and
# dependencies in a thread pool, but `async def` ones on the event loop, where
# every query blocks all other requests. So `async def` is only for endpoints
# that await something, and never for dependencies that use the session.


def awaits_something(function) -> bool:
    source = textwrap.dedent(inspect.getsource(function))
    return any(
        isinstance(node, (ast.Await, ast.AsyncWith, ast.AsyncFor))
        for node in ast.walk(ast.parse(source))
    )


def dependency_calls(dependant) -> list:
    calls = []
    for dependency in dependant.dependencies:
        if dependency.call is not None:
            calls.append(dependency.call)
        calls.extend(dependency_calls(dependency))
    return calls


def api_routes(routes=None) -> list[APIRoute]:
    found = []
    for route in app.routes if routes is None else routes:
        if isinstance(route, APIRoute):
            found.append(route)
        # Since FastAPI 0.16x, include_router() wraps each router instead of
        # copying its routes into app.routes
        included = getattr(route, "original_router", None)
        if included is not None:
            found.extend(api_routes(included.routes))
    return found


def test_async_endpoints_await_something():
    violations = [
        f"{', '.join(sorted(route.methods))} {route.path} ({route.endpoint.__name__})"
        for route in api_routes()
        if inspect.iscoroutinefunction(route.endpoint)
        and not awaits_something(route.endpoint)
    ]
    assert violations == [], (
        "These endpoints are `async def` but never await; make them plain `def` "
        "so their database calls don't block the event loop:\n" + "\n".join(violations)
    )


def test_async_dependencies_do_not_use_the_session():
    violations = sorted(
        {
            f"{call.__module__}.{call.__name__}"
            for route in api_routes()
            for call in dependency_calls(route.dependant)
            if inspect.iscoroutinefunction(call)
            and "session" in inspect.signature(call).parameters
        }
    )
    assert violations == [], (
        "These dependencies are `async def` and use the database session; make "
        "them plain `def`:\n" + "\n".join(violations)
    )


def test_event_loop_checks_find_routes():
    assert len(api_routes()) > 100


# --- Response models (#328) ------------------------------------------------------
# Every endpoint declares what it returns, so the OpenAPI document describes
# the response and table models don't leak into responses unnoticed.


def test_endpoints_declare_response_models():
    missing = sorted(
        f"{method} {route.path}"
        for route in api_routes()
        for method in route.methods
        if route.response_model is None and route.status_code != 204
    )
    assert missing == [], (
        "These endpoints have no response model; add response_model=... to the "
        "decorator:\n" + "\n".join(missing)
    )


def response_types(annotation) -> list:
    """The annotation and every type nested in it (list[...], ... | None)."""
    return [
        annotation,
        *(t for arg in get_args(annotation) for t in response_types(arg)),
    ]


SCALARS = {str, int, float, bool, type(None)}


def is_api_schema(response_model) -> bool:
    if any(hasattr(t, "__table__") for t in response_types(response_model)):
        return False  # table models leak database fields into the API
    if response_model is dict or get_origin(response_model) is dict:
        return False  # lists are arrays; named fields belong in a model
    if response_model in SCALARS:
        return False  # a bare value can't grow new fields
    args = set(get_args(response_model))
    return get_origin(response_model) is list or not args or not args <= SCALARS


def test_responses_are_api_schemas():
    wrong = sorted(
        f"{','.join(sorted(route.methods))} {route.path}: {route.response_model}"
        for route in api_routes()
        if route.response_model is not None and not is_api_schema(route.response_model)
    )
    assert wrong == [], "Respond with an APLGLBaseModel read schema: " + ", ".join(
        wrong
    )


# --- Status codes (#328) ---------------------------------------------------------


# POST endpoints that create a record return 201 with it; every other POST is an
# action (login, validate, submit, ...) and returns 200
CREATE_ENDPOINTS = {
    "/courses/",
    "/flights/",
    "/free-agents/flight/",
    "/free-agents/tournament/",
    "/golfers/",
    "/handicaps/qualifying-score/official-index",
    "/handicaps/qualifying-score/round",
    "/matches/",
    "/officers/",
    "/payments/paypal/orders",
    "/rounds/",
    "/rounds/hole_results/",
    "/seasons/",
    "/substitutes/",
    "/teams/",
    "/tournaments/",
}


def test_creates_return_201():
    posts = {
        route.path: route.status_code
        for route in api_routes()
        if "POST" in route.methods
    }
    assert CREATE_ENDPOINTS <= posts.keys()
    wrong = sorted(
        f"POST {path}: {code}"
        for path, code in posts.items()
        if (code == 201) != (path in CREATE_ENDPOINTS)
    )
    assert wrong == [], (
        "POST endpoints that create a record return 201, and are listed in "
        "CREATE_ENDPOINTS; actions return 200: " + ", ".join(wrong)
    )


def test_deletes_return_no_content():
    wrong = sorted(
        f"DELETE {route.path}: {route.status_code}"
        for route in api_routes()
        if "DELETE" in route.methods and route.status_code != 204
    )
    assert wrong == [], "DELETE endpoints return 204 with no body: " + ", ".join(wrong)


# 401 means "not logged in": a missing, invalid or expired token, or a wrong
# password. A logged-in user who may not do something gets 403.
LOGIN_FAILURES = {
    ("app/routers/users.py", "Incorrect username or password"),
    ("app/routers/users.py", "Incorrect username or old password"),
}


def find_401_details(source: str) -> list[str]:
    """The detail of every HTTPException raised with status 401."""
    details = []
    for node in ast.walk(ast.parse(source)):
        if not (
            isinstance(node, ast.Call)
            and getattr(node.func, "id", "") == "HTTPException"
        ):
            continue
        keywords = {kw.arg: kw.value for kw in node.keywords}
        code = ast.unparse(keywords.get("status_code", ast.Constant(None)))
        if "401" in code or "UNAUTHORIZED" in code:
            detail = keywords.get("detail")
            details.append(
                detail.value
                if isinstance(detail, ast.Constant)
                else ast.unparse(detail)
            )
    return details


def test_permission_errors_are_403():
    unexpected = [
        (path.relative_to(ROOT).as_posix(), detail)
        for path in sorted((ROOT / "app/routers").glob("*.py"))
        for detail in find_401_details(path.read_text(encoding="utf-8"))
        if (path.relative_to(ROOT).as_posix(), detail) not in LOGIN_FAILURES
    ]
    assert unexpected == [], "Use 403 for permission errors: " + repr(unexpected)


def test_find_401_details():
    source = textwrap.dedent(
        """
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="a")
        raise HTTPException(status_code=HTTPStatus.UNAUTHORIZED, detail=f"b {x}")
        raise HTTPException(status_code=401, detail="c")
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="d")
        """
    )
    assert find_401_details(source) == ["a", "f'b {x}'", "c"]
