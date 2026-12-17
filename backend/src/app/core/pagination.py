"""Cursor pagination schema shared by list endpoints.

We use keyset ("cursor") pagination on UUIDv7 IDs instead of OFFSET: it stays fast on large
tables and does not skip or repeat rows when new rows are inserted between page loads.
"""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, Field

DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 200


class PageParams(BaseModel):
    limit: int = Field(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE)
    after: UUID | None = None


class Page[ItemT](BaseModel):
    items: list[ItemT]
    next_cursor: UUID | None = Field(
        default=None, description="Pass as `after` to fetch the next page; null on the last page."
    )
