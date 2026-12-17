# 0007 – Static-export frontend behind Caddy

- Status: Accepted
- Date: 2026-12-17

## Context
The dashboard is an authenticated app. SEO and server rendering bring nothing, and a Node
server in production costs memory, patching and another process to monitor.

## Decision
Build Next.js with `output: "export"` and serve the files from Caddy, which also terminates
TLS (automatic certificates) and reverse-proxies `/api` and `/health` to FastAPI. Same origin
means no CORS in production. Data is fetched client-side with TanStack Query.

## Consequences
- Production frontend = static files: cheap, fast, nearly nothing to attack.
- No server-only Next features (server actions, request-time rendering, image optimisation,
  Cache Components). Dynamic routes need client-side params or `generateStaticParams`.
- If a server is ever needed, switch to `output: "standalone"` and add a container. The code
  structure does not change.
