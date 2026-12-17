"""Write the API's OpenAPI schema to a file (the frontend generates TypeScript types from it).

Usage:  uv run python scripts/export_openapi.py ../frontend/openapi.json

CI runs this and fails if the committed schema is out of date, so frontend types can never
silently drift from the backend.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

# Schema generation needs no real database or Redis; placeholders satisfy settings validation.
os.environ.setdefault("APP_ENV", "local")
os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://unused:unused@localhost/unused")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")

from app.main import create_app


def main() -> None:
    output = Path(sys.argv[1] if len(sys.argv) > 1 else "openapi.json")
    schema = create_app().openapi()
    output.write_text(json.dumps(schema, indent=2, sort_keys=True) + "\n")
    sys.stderr.write(f"Wrote {output}\n")


if __name__ == "__main__":
    main()
