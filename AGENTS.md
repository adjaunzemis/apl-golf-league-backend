# AGENTS.md (Backend)

## Purpose
Defines architecture, conventions, and expectations for backend development.

---

## 🏗️ Architecture

- Framework: FastAPI (async-first)
- ORM: SQLModel
- Database: PostgreSQL
- Pattern: Service / Repository pattern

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

## 🧠 Services Layer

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

- Use pytest
- Required for:
  - new endpoints
  - service logic

### Coverage expectations:
- happy path
- edge cases
- invalid inputs

---

## 🔒 Data Integrity

- Never trust frontend input
- Validate in services layer
- Fail loudly with clear error messages

---

## ⚙️ Async & Performance

- Prefer async endpoints
- Avoid blocking calls
- Use dependency injection for DB sessions

---

## 🔄 Migrations

- Ensure schema changes are handled properly
- Keep migrations small and reversible

---

## 🔄 Git

- Small, focused commits
- Conventional commit messages:
  - feat:
  - fix:
  - refactor:
  - test:

---

## ⚠️ Constraints

- Do NOT break existing API contracts
- Do NOT mix business logic into endpoints
- Avoid large refactors unless required

---

## 🎯 Definition of Done

- Feature implemented
- Tests added and passing
- Code follows architecture
- Clear commit message
