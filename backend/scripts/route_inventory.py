"""Write docs/security/route-inventory.md: who may call each API route.

Usage:  uv run python scripts/route_inventory.py ../docs/security/route-inventory.md

A test fails when the committed file is out of date (tests/architecture/test_route_inventory.py).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("APP_ENV", "local")
os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://unused:unused@localhost/unused")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("AUTH_ACCESS_TOKEN_SECRET", "unused-for-schema-export-0123456789abcdef")
os.environ.setdefault("AUTH_REFRESH_TOKEN_PEPPER", "unused-for-schema-export-0123456789abcdef")
# A throwaway key used only by tests and tooling, never by a real deployment.
os.environ.setdefault(
    "ENCRYPTION_KEYS",
    "cbz2tPUCGXmCmY0Ws1Mg0c7PLdNzm92qHR7ZpM-76R4=",  # gitleaks:allow
)
os.environ["APP_ENV_FILE"] = ""

from app.api.inventory import render_markdown, route_inventory
from app.main import create_app


def main() -> None:
    output = Path(sys.argv[1] if len(sys.argv) > 1 else "route-inventory.md")
    output.write_text(render_markdown(route_inventory(create_app())))
    sys.stderr.write(f"Wrote {output}\n")


if __name__ == "__main__":
    main()
