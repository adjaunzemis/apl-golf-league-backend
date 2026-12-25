# APL Golf League Backend

[![Code Quality](https://github.com/adjaunzemis/apl-golf-league-backend/actions/workflows/code-quality.yml/badge.svg?branch=main)](https://github.com/adjaunzemis/apl-golf-league-backend/actions/workflows/code-quality.yml?query=branch%3Amain)
[![Coverage](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadjaunzemis%2Fapl-golf-league-backend%2Fbadges%2Fcoverage.json)](https://github.com/adjaunzemis/apl-golf-league-backend/actions/workflows/code-quality.yml?query=branch%3Amain)
[![Branch Coverage](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadjaunzemis%2Fapl-golf-league-backend%2Fbadges%2Fbranches.json)](https://github.com/adjaunzemis/apl-golf-league-backend/actions/workflows/code-quality.yml?query=branch%3Amain)

The backend server for the APL Golf League website, containing the relevant databases and APIs.

## Development

This project uses `uv` for package management including virtual environments and dependencies.

```sh
uv venv -p 3.15
source .venv/bin/activate # on unix-based systems, or
.venv/Scripts/activate # on Windows
uv sync --dev
```

## Project layout

- `app/routers/`: API endpoints (thin: validation, auth, HTTP status codes)
- `app/tasks/`: longer-running and service-like logic (handicap updates, scheduling, statistics)
- `app/database/`: the repository layer, the **only** code that queries or writes the database
- `app/integrations/`: clients for outside services (PayPal)
- `app/models/`: SQLModel tables and API schemas
- `migrations/`: Alembic migrations
- `docs/`: reference documentation, including the league's [scoring and handicapping rules](docs/scoring-and-handicapping.md)

See [`AGENTS.md`](AGENTS.md) for architecture rules, conventions and the development workflow.

## Tests

Run `uv run pytest tests` for the test suite, or `uv run pytest tests --cov --cov-report=html` for a coverage report in `htmlcov/`.

- Tests use an in-memory SQLite database with foreign keys enforced; no local database or `.env` is needed.
- To run them against PostgreSQL, as CI also does, set `TEST_DATABASE_URL` to an empty database, e.g. `TEST_DATABASE_URL=postgresql+psycopg://test:test@localhost:5432/test uv run pytest tests`. The tests drop and recreate all tables in it.
- Coverage measures lines and branches for `app/`, excluding the one-off data scripts and `app/main.py`. CI fails if total coverage drops below the `fail_under` threshold in `pyproject.toml`.
- `tests/test_architecture.py` checks that only `app/database/` accesses the database.

## Linting

Ruff runs through pre-commit (install the hook once with `uv run pre-commit install`). It checks import sorting, pyflakes errors and timezone-naive datetimes, and formats the code:

```sh
uv run ruff check .
uv run ruff format .
```

## Deployment

This project uses GitHub Actions to deploy to the application hosted on a Digital Ocean droplet. The application is comprised of several docker containers that are orchestrated with several `docker-compose` files.

### Staging Environment

A staging environment is used to deploy new images for testing, along with an accompanying staging frontend.

To deploy the API to the staging environment, create and push a development tag that matches the format `v*.*.*.dev*` such as:

```sh
git tag vX.Y.Z.devN
git push --tags
```

The GitHub Action triggered by this push will build and push the image to the GitHub Container Registry (ghcr.io), then ssh into the server (Digital Ocean Droplet) to pull that image from the registry, update an environment variable that defines the staging tag to match, and run the deploy script to stop the existing container and stand up the new one.

### Production Environment

Similarly, the production environment uses GitHub Actions for deploying new APIs. Simply push a new tag with `v*.*.*` (no `devN` suffix) format instead:

```sh
git tag vX.Y.Z
git push --tags
```

### PayPal

The API creates and captures PayPal orders itself (#505), with a PayPal REST app's credentials. Set them in each environment's env file:

| Setting | Staging and local dev | Production |
|---|---|---|
| `PAYPAL_ENVIRONMENT` | `sandbox` (the default) | `live` |
| `PAYPAL_CLIENT_ID` | the sandbox app's client id | the live app's client id |
| `PAYPAL_CLIENT_SECRET` | the sandbox app's secret | the live app's secret |
| `PAYPAL_CURRENCY` | `USD` (the default) | `USD` |

The apps are under *Apps & Credentials* in the [PayPal developer dashboard](https://developer.paypal.com/dashboard/applications), with a Sandbox/Live switch. Sandbox buyer accounts for test payments are under *Testing Tools > Sandbox Accounts*.

- Without a client id and secret the API still starts, and the PayPal endpoints answer 503. The frontend gets the client id from `GET /payments/paypal/config`, so staging always uses sandbox and production live.
- Never put live credentials in staging: payments made there would be real.
- `tests/integrations/test_integrations_paypal.py` has one test against PayPal sandbox. It runs when `PAYPAL_SANDBOX_CLIENT_ID` and `PAYPAL_SANDBOX_CLIENT_SECRET` are set, and is skipped otherwise (as in CI).

## Migrations

The database schema comes only from the `alembic` migrations in `migrations/versions/`. The container applies them (`alembic upgrade head`) before starting the API.

After changing a model:

```shell
uv run alembic revision --autogenerate -m "describe the change"   # generate a migration
# review and edit the generated file in migrations/versions/
uv run alembic upgrade head                                      # apply it
uv run alembic check                                             # models and migrations agree
```

The commands use the database from the app settings (`.env`). To target another database, add `-x db_url=postgresql+psycopg://user:password@host:5432/name`, as CI does, and `-x schema=public` if the database user's default `search_path` doesn't include the app's schema (without `db_url`, the schema comes from `APL_GOLF_LEAGUE_API_DATABASE_SCHEMA`).

### Databases created before Alembic

The first migration, `68f0bb117773_baseline_production_schema.py`, recreates the schema production and staging had before Alembic managed them. Those databases already have it, so mark them as being at that revision **once, before the first deployment that runs migrations**. Otherwise `alembic upgrade head` tries to create tables that exist, and the container fails to start.

```shell
uv run alembic -x db_url=postgresql+psycopg://user:password@host:5432/name -x schema=public stamp 68f0bb117773
```

Or run the same in a SQL client such as pgAdmin, in the app's schema (`APL_GOLF_LEAGUE_API_DATABASE_SCHEMA`, here `public`):

```sql
BEGIN;
SET LOCAL ROLE <api_user>;  -- only needed if you're connected as another user, such as an admin
CREATE TABLE public.alembic_version (
    version_num VARCHAR(32) NOT NULL,
    CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)
);
INSERT INTO public.alembic_version (version_num) VALUES ('68f0bb117773');
COMMIT;
```

`<api_user>` is the API's database user (`APL_GOLF_LEAGUE_API_DATABASE_USER`), which must own the tables and `alembic_version`. Otherwise the migrations can't alter the tables or record their progress. If `SET LOCAL ROLE` is refused, connect as the API's user instead.

The next start of the container then applies the migrations after the baseline. A new, empty database needs no stamp: `upgrade head` builds it from the baseline.

### Copying production into staging

Production's tables are owned by its database user, and its backups revoke everyone else's access to the `public` schema. Restore a production backup into an empty staging database as the staging API user, leaving out owners and privileges, or the staging API can't use the tables (the migrations fail with "no schema has been selected to create in"):

- pgAdmin **Restore…**: General → Role name: the staging API user; Data Options → Do not save: **Owner** and **Privileges**.
- Or: `pg_restore --no-owner --no-privileges --role=<staging_user> --dbname=<staging_db> <file>.backup`

To restore production itself from its backup, keep owners and privileges (the defaults).
