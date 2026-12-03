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
  - Services layer: planned in #302. Until then, routers and `app/tasks/` (service-like logic) call the repositories directly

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

---

## 🧠 Services Layer (planned, #302)

- Contains ALL business logic
- Must be independent of FastAPI
- Must NOT directly query DB (use repositories)
- Should be easily unit testable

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
- When one call writes several records (e.g. nested upserts), raise `app.database.exceptions.NotFoundError` naming the missing record; the caller rolls back and maps it to a 404
- Never raise `HTTPException` or import FastAPI; the caller maps results to HTTP status codes
- Writes call `session.flush()` (and `session.refresh()` when needed), never `session.commit()`
- The caller (router or task) owns the transaction: it calls `session.commit()` once per unit of work, then `session.refresh()` on any object it returns
- Callers import the module, not single functions: `from app.database import seasons as db_seasons`
- Every function has tests in `tests/database/test_database_<module>.py`; write endpoints have a commit check (roll back the session after the request and assert the change is still there)
- `tests/test_architecture.py` fails if routers, tasks, utilities or models access the database directly (anything beyond `session.commit()`, `refresh()` and `rollback()`)
- Exception: the standalone scripts (`app/init_apl_database.py`, `app/add_test_entries_to_database.py`, `app/validate_database_entries.py`) are not converted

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
- Tests use in-memory SQLite with foreign keys enforced, so parent rows must exist. CI also runs them against PostgreSQL (`TEST_DATABASE_URL`, see `tests/conftest.py`), where each test runs in a transaction that is rolled back. Use the shared fixtures instead of made-up ids:
  - `league` (`tests/league_fixture.py`): a course, divisions, a flight with a scored match, and a tournament with a round
  - `base_records` (`tests/conftest.py`): parent rows with fixed ids (course 1, tees 1–2, division 1, golfers 1–5, flights 1–3, tournaments 1–3, teams 1–2)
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

1. **Analyze** the relevant endpoints, tasks and repositories, and the current data flow. Note inconsistencies or missing validation.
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
- Leave the one-off data scripts unchanged (`app/init_apl_database.py`, `app/add_test_entries_to_database.py`, `app/validate_database_entries.py`, `process_*.py`)

---

## 🎯 Definition of Done

- Feature implemented
- Tests added and passing
- Code follows architecture
- Clear commit message
