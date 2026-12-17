# syntax=docker/dockerfile:1.7
# The edge: Caddy terminates HTTPS (automatic Let's Encrypt certificates), serves the static
# dashboard, and proxies /api and /health to the FastAPI container.
# Build context: repository root (docker compose sets this).

FROM node:22-alpine AS frontend
RUN corepack enable
WORKDIR /frontend
COPY frontend/package.json frontend/pnpm-lock.yaml frontend/pnpm-workspace.yaml ./
RUN --mount=type=cache,target=/root/.local/share/pnpm/store pnpm install --frozen-lockfile
COPY frontend/ ./
# Empty = same origin: the browser calls /api on the same host that served the page.
ARG NEXT_PUBLIC_API_BASE_URL=""
ENV NEXT_PUBLIC_API_BASE_URL=${NEXT_PUBLIC_API_BASE_URL} NEXT_TELEMETRY_DISABLED=1
RUN pnpm build

FROM caddy:2-alpine
COPY deploy/caddy/Caddyfile /etc/caddy/Caddyfile
COPY --from=frontend /frontend/out /srv
