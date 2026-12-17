"""Facts about the HTTP caller that security code needs (IP address, browser)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request


@dataclass(frozen=True, slots=True)
class RequestMeta:
    # Behind Caddy, uvicorn's --proxy-headers sets this from X-Forwarded-For, but only for
    # requests coming from the trusted proxy network (FORWARDED_ALLOW_IPS).
    ip_address: str | None
    user_agent: str | None


def get_request_meta(request: Request) -> RequestMeta:
    return RequestMeta(
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )


ClientMeta = Annotated[RequestMeta, Depends(get_request_meta)]
