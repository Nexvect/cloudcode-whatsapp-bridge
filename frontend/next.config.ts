import type { NextConfig } from "next";

/**
 * The dashboard is built as STATIC files (`output: "export"` → `out/`), served by Caddy in
 * production. No Node.js server runs in production: less RAM, less attack surface, lower cost.
 *
 * Consequence: no server-side features (Server Actions, cookies() in components, Cache
 * Components). All data is fetched in the browser from the FastAPI backend, which is the only
 * place business rules and authorization live.
 */
const nextConfig: NextConfig = {
  output: "export",
  trailingSlash: true, // `/status` is emitted as `/status/index.html`: simple for any static server
  images: { unoptimized: true }, // image optimisation needs a server
  reactStrictMode: true,
  poweredByHeader: false,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
