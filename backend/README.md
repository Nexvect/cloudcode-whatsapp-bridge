# Backend

FastAPI API and Celery workers for CloudCode WhatsApp Bridge. See the [root README](../README.md)
for setup and [docs/architecture.md](../docs/architecture.md) for how the code is organised.

```bash
uv sync                                            # install
uv run uvicorn app.main:create_app --factory --reload
uv run pytest                                      # needs postgres + redis (see tests/conftest.py)
uv run ruff check . && uv run mypy && uv run lint-imports
```
