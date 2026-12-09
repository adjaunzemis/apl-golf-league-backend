# ---------- Builder ----------
FROM python:3.15-slim@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e AS builder

# Install build dependencies (only needed here)
RUN apt-get update && apt-get install -y \
    gcc \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Install uv
COPY --from=ghcr.io/astral-sh/uv:latest@sha256:b22461f453ec935bce4a4c3f81f6a0b108868936a28d19ba268187a561bb27af /uv /uvx /bin/

WORKDIR /app

# Copy dependency files first (for caching)
COPY pyproject.toml uv.lock ./

ARG VERSION=v0.0.0
RUN sed -i "s/^version = .*/version = \"${VERSION}\"/" pyproject.toml

# Install dependencies into /app/.venv
RUN uv sync --frozen

# ---------- Runtime ----------
FROM python:3.15-slim@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e

# Install runtime dependency for postgres
RUN apt-get update && apt-get install -y \
    libpq5 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy virtualenv from builder
COPY --from=builder /app/.venv /.venv

# Copy application code
COPY ./app /app/app
COPY --from=builder /app/pyproject.toml /app/pyproject.toml
COPY ./alembic.ini /alembic.ini
COPY ./migrations /migrations

ENV PATH="/.venv/bin:$PATH"

# Bring the database schema up to date, then start the API. Migrations are the
# only source of the schema (#327); the app no longer creates tables itself.
# Run Alembic as a module: the venv moved from /app/.venv, so its scripts'
# shebangs point at a Python that does not exist.
CMD ["sh", "-c", "python -m alembic -c /alembic.ini upgrade head && exec python -m app.main"]
