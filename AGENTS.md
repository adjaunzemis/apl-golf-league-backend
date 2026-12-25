# AGENTS.md (Backend)

## Purpose
Defines architecture, conventions, and expectations for backend development.

---

## 🏗️ Architecture

- Framework: FastAPI (async-first)
- ORM: SQLModel
- Database: PostgreSQL
- Pattern: Service / Repository pattern
  - Repository layer: `app/database/` (the only code that touches the database)
  - Services layer: `app/services/` (#302), all business logic. Request and response schemas the services use live in `app/models/`, not in routers
  - Integrations: `app/integrations/` (#505), clients for outside services (PayPal). Services take a client as an argument, as they take the session; routers get it from a dependency (`get_paypal_client`), and tests pass a fake. No FastAPI imports and no database access here either

---

## 🧩 API Design

- Use RESTful conventions
- Keep endpoints thin (no business logic)
- Use APLGLBaseModel (a subclass of Pydantic/SQLModel) schemas for all inputs/outputs
- Always use explicit typing

### Endpoints
- Validate inputs at boundary
- Return consistent response models
- Use proper HTTP status codes
- Errors: repositories and services raise `app.exceptions` errors (`ValidationError` 400, `ForbiddenError` 403, `NotFoundError` 404, `ConflictError` 409; for outside services, `UpstreamServiceError` 502 and `ServiceUnavailableError` 503). A global handler (`app/exception_handlers.py`) turns them into `{"detail": ...}` responses, so routers don't catch them to convert. Routers still raise `HTTPException` for authorization and request-level checks

### Response standard (#328)
New and changed endpoints follow this. Existing endpoints are moved to it in small PRs, because each change alters the API contract; list the changes for the frontend in the PR.

| Request | Status | Body |
|---|---|---|
| `GET` one resource | 200 | its read model |
| `GET` a list | 200 | JSON array of read models |
| `GET` a paged list (`offset`/`limit`) | 200 | `{"num_<things>": total, "<things>": [...]}` |
| `POST` create | 201 | the created resource's read model |
| `PUT` / `PATCH` | 200 | the updated resource's read model |
| `DELETE` | 204 | none |
| `POST` action (`/validate`, `/submit`, ...) | 200 | a named response model (204 if nothing to return; 202 if the work continues in the background) |

- Declare `response_model` (or `status_code=204`) on every endpoint. No untyped `dict`, bare scalars or strings: wrap them in a model. Never return table models. `tests/test_architecture.py` checks these, and lists the `POST` endpoints that create (201).
- Errors use `{"detail": "<message>"}`: 400 business rule broken (`ValidationError`), 401 not logged in or bad token, 403 logged in but not allowed, 404 missing record (`NotFoundError`), 409 conflicts with current state, e.g. duplicate, already submitted, locked (`ConflictError`), 422 malformed request body (FastAPI validation only), 502 an outside service such as PayPal failed (`UpstreamServiceError`), 503 a feature this server isn't set up for (`ServiceUnavailableError`), 500 unexpected only.
- Permission checks in routers raise `HTTPException(status_code=403)`; `tests/test_architecture.py` fails on a 401 other than a login failure.

---

## 🧠 Services Layer (`app/services/`, #302)

- Contains ALL business logic
- Must be independent of FastAPI: raise `app.exceptions` errors, never `HTTPException` (`tests/test_architecture.py` fails on a `fastapi` import)
- Must NOT directly query DB (use repositories)
- Should be easily unit testable

### Conventions
- One module per area (e.g. `app/services/golfers.py`); routers import it as `from app.services import golfers as golfers_service`
- Functions take `session: Session` as the first positional argument and have explicit return types
- A service function that writes owns the transaction: it calls `session.commit()` once, then `session.refresh()` on what it returns
- Don't change the caller's input models; use `model_copy(update=...)`
- Routers keep authorization checks and call repositories directly only for simple reads
- Tests go in `tests/services/test_services_<module>.py`, calling the service directly

---

## 🗄️ Repository Layer

- Encapsulates all database access
- No business logic
- Returns domain models, not raw queries
- Keep queries simple and readable

### Conventions (`app/database/`)
- One module per aggregate (e.g. `app/database/seasons.py`); engine and session setup live in `app/database/session.py`
- Functions take `session: Session` as the first positional argument and have explicit return types
- Return SQLModel tables or `APLGLBaseModel` read models; return `None` for not found
- When one call writes several records (e.g. nested upserts), raise `app.exceptions.NotFoundError` naming the missing record. The global handler maps it to a 404, and the request's session is closed without committing
- Never raise `HTTPException` or import FastAPI; the caller maps results to HTTP status codes
- Writes call `session.flush()` (and `session.refresh()` when needed), never `session.commit()`
- The caller (a service) owns the transaction: it calls `session.commit()` once per unit of work, then `session.refresh()` on any object it returns
- Callers import the module, not single functions: `from app.database import seasons as db_seasons`
- Every function has tests in `tests/database/test_database_<module>.py`; write endpoints have a commit check (roll back the session after the request and assert the change is still there)
- `tests/test_architecture.py` fails if routers, services, utilities or models access the database directly (anything beyond `session.commit()`, `refresh()` and `rollback()`)
- Exception: the standalone scripts (`app/init_apl_database.py` and `scripts/`) are not converted

---

## 🧱 Models

- Use SQLModel for persistence
- Separate API schemas when necessary
- Avoid leaking DB models into API responses

---

## 🧪 Testing

- Use pytest: `uv run pytest tests` (CI runs `--cov` and fails below the `fail_under` threshold in `pyproject.toml`)
- Required for:
  - new endpoints
  - service logic

### Coverage expectations:
- happy path
- edge cases
- invalid inputs

### Conventions
- Tests use in-memory SQLite with foreign keys enforced, so parent rows must exist. CI also runs them against PostgreSQL (`TEST_DATABASE_URL`, see `tests/conftest.py`), where each test runs in a transaction that is rolled back. Never assume generated ids (1, 2, ...): use the ids of the records the test or fixture creates. On SQLite each table's generated ids start at a different offset (1001, 2001, ...), so such an assumption fails locally. Use the shared fixtures instead of made-up ids:
  - `league` (`tests/league_fixture.py`): a course, divisions, a flight with a scored match, and a tournament with a round
  - `base_records` (`tests/conftest.py`): parent rows with fixed ids (course 1, tees 1–2, division 1, golfers 1–5, flights 1–3, tournaments 1–3, teams 1–2); it moves the PostgreSQL sequences past them
- Write endpoints get a commit check: call `session.rollback()` after the request and assert the change is still there
- Use timezone-aware datetimes (`datetime.now(timezone.utc)`, `tzinfo=timezone.utc`); SQLModel rejects naive ones
- Don't depend on a local `.env` (CI has none); set required settings in the test
- Known pre-existing bugs are recorded as `@pytest.mark.xfail(strict=True, reason="... #<issue>")` and fixed in their own PR, which removes the marker. Aim for no `xfail`s.

---

## 🔒 Data Integrity

- Never trust frontend input
- Validate in services layer
- Fail loudly with clear error messages

---

## ⚙️ Async & Performance

- Avoid blocking the event loop: the database session is synchronous, so use `async def` only for endpoints that `await`; use plain `def` otherwise (FastAPI runs those in a thread pool). See #325.
  - The same goes for dependencies and background tasks that use the session: plain `def`. `tests/test_architecture.py` fails on an `async def` endpoint that never awaits, or an `async def` dependency that takes the session
- Use dependency injection for DB sessions

---

## 🔄 Migrations

- Alembic migrations (`migrations/versions/`) are the only source of the schema; the app never creates tables. The container runs `alembic upgrade head` before starting the API
- The first migration is a baseline of the production schema from before Alembic (names from its MySQL conversion included); don't edit it. Databases from before Alembic are stamped at it once (see `README.md`)
- Every model change that affects the schema needs a migration in the same PR: generate it with `alembic revision --autogenerate -m "..."`, then review and edit it (autogenerate misses some changes, such as enum values)
- Keep migrations small and reversible: CI upgrades an empty database to head, runs `alembic check` (models must match the migrations), then downgrades to base and upgrades again
- Tests build their schema with `SQLModel.metadata.create_all`, so they don't check migrations

---

## 🧹 Linting

- Ruff via pre-commit (`uv run pre-commit install`): import sorting (`I`), pyflakes (`F`) and timezone-naive datetimes (`DTZ`)
- `uv run ruff check .` and `uv run ruff format --check .` must pass

---

## 🔄 Git & Pull Requests

- Small, focused commits
- Conventional commit messages:
  - feat:
  - fix:
  - refactor:
  - test:
  - docs:, chore:, build: (docs, tooling, config)
- One concern per PR, linked to its issue; open as a draft for review
- Stack PRs when one depends on another (each PR's base is the previous branch); otherwise branch from `main`

---

## 🧭 Workflow

1. **Analyze** the relevant endpoints, services and repositories, and the current data flow. Note inconsistencies or missing validation.
2. **Plan**: steps, files to change, where validation and logic belong. Wait for confirmation on complex tasks.
3. **Implement** one step at a time, reviewing each change.
4. **Test**: add tests (valid, invalid, edge cases); debug failures before continuing.
5. **Review** for architectural violations, missing validation and unnecessary complexity.
6. **Commit** with a clear message, and summarize what changed, why, and any follow-ups.

### Refactoring
- First write tests against the **current** code and commit them separately; then refactor with those tests passing
- Confirm the API contract is unchanged, for example by comparing the generated OpenAPI document (`app.openapi()`) before and after
- Don't fix bugs found during a refactor in the same PR: record each with a strict `xfail` and an issue, and fix it separately

---

## ⚠️ Constraints

- Do NOT break existing API contracts
- Do NOT mix business logic into endpoints
- Do NOT access the database outside `app/database/`
- Do NOT skip tests
- Do NOT refactor unrelated code
- Avoid large refactors unless required
- Leave the one-off data scripts unchanged (`app/init_apl_database.py`, `scripts/`)

---

## 🎯 Definition of Done

- Feature implemented
- Tests added and passing
- Code follows architecture
- Clear commit message
