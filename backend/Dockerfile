# syntax=docker/dockerfile:1.7
# One image, several roles: API, Celery worker, Celery beat, migrations (different commands).
# Builds for amd64 (laptops, x86 servers) and arm64 (AWS Graviton: t4g/m7g) with docker buildx.

ARG PYTHON_VERSION=3.13

FROM ghcr.io/astral-sh/uv:0.13 AS uv

# --- base: Python + uv ------------------------------------------------------------------------
FROM python:${PYTHON_VERSION}-slim AS base
COPY --from=uv /uv /usr/local/bin/uv
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /app

# --- dev: all dependencies, source mounted from the host, auto-reload ---------------------------
FROM base AS dev
COPY pyproject.toml uv.lock README.md ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-install-project
COPY alembic.ini ./
ENV PATH=/opt/venv/bin:$PATH PYTHONPATH=/app/src
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--reload", "--reload-dir", "/app/src"]

# --- builder: production dependencies + the app installed as a package -------------------------
FROM base AS builder
COPY pyproject.toml uv.lock README.md ./
# Dependencies first (cached layer), then the project: code edits do not re-download packages.
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-editable

# --- runtime: small, no build tools, non-root -------------------------------------------------
FROM python:${PYTHON_VERSION}-slim AS runtime
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --home-dir /app --shell /usr/sbin/nologin app
WORKDIR /app
COPY --from=builder /opt/venv /opt/venv
COPY alembic.ini ./
COPY migrations ./migrations
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
USER app
EXPOSE 8000
# Behind Caddy on a private network: trust X-Forwarded-* only from the proxy's network.
ENV FORWARDED_ALLOW_IPS=172.16.0.0/12
CMD ["sh", "-c", "exec uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips \"$FORWARDED_ALLOW_IPS\" --no-server-header"]
