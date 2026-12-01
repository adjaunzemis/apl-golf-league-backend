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

## Tests

Run `uv run pytest tests` for the test suite, or `uv run pytest tests --cov --cov-report=html` for a coverage report in `htmlcov/`. Coverage counts every file under `app/`, including ones no test imports, and measures both lines and branches.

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

## Migrations

This project uses `alembic` for database migrations.
TODO: Document common commands/procedures for generating and applying migrations.
