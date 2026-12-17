"""Turn every error into ONE consistent JSON shape (spec section 21.8):

    {"error": {"code": "...", "message": "...", "details": {...}, "request_id": "req_..."}}

Unexpected exceptions become a generic 500. The real exception is logged (with the request ID,
so support can find it), but it is NEVER sent to the client: stack traces leak internals.
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.context import get_request_id
from app.core.errors import AppError, ErrorKind, RateLimitedError
from app.core.logging import get_logger

logger = get_logger(__name__)

STATUS_BY_KIND: dict[ErrorKind, int] = {
    ErrorKind.VALIDATION: HTTPStatus.UNPROCESSABLE_ENTITY,
    ErrorKind.AUTHENTICATION: HTTPStatus.UNAUTHORIZED,
    ErrorKind.PERMISSION: HTTPStatus.FORBIDDEN,
    ErrorKind.NOT_FOUND: HTTPStatus.NOT_FOUND,
    ErrorKind.CONFLICT: HTTPStatus.CONFLICT,
    ErrorKind.RATE_LIMITED: HTTPStatus.TOO_MANY_REQUESTS,
    ErrorKind.TOO_LARGE: HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
    ErrorKind.UNAVAILABLE: HTTPStatus.SERVICE_UNAVAILABLE,
    ErrorKind.INTERNAL: HTTPStatus.INTERNAL_SERVER_ERROR,
}

_CODE_BY_HTTP_STATUS = {
    HTTPStatus.NOT_FOUND: "NOT_FOUND",
    HTTPStatus.METHOD_NOT_ALLOWED: "METHOD_NOT_ALLOWED",
    HTTPStatus.UNAUTHORIZED: "AUTHENTICATION_REQUIRED",
    HTTPStatus.FORBIDDEN: "PERMISSION_DENIED",
}


def error_response(
    status_code: int,
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "code": code,
                "message": message,
                "details": details or {},
                "request_id": get_request_id(),
            }
        },
        headers=headers,
    )


async def handle_app_error(_request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AppError)  # noqa: S101  # registered for AppError only
    status_code = STATUS_BY_KIND[exc.kind]
    if status_code >= HTTPStatus.INTERNAL_SERVER_ERROR:
        logger.error("app_error", code=exc.code, exc_info=exc)
        # Internal errors (e.g. TENANT_MISMATCH) are bugs: hide their details from clients.
        if exc.kind is ErrorKind.INTERNAL:
            return error_response(status_code, "INTERNAL_ERROR", AppError.default_message)
    headers = (
        {"Retry-After": str(exc.retry_after_seconds)} if isinstance(exc, RateLimitedError) else None
    )
    return error_response(status_code, exc.code, exc.message, exc.details, headers=headers)


async def handle_validation_error(_request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)  # noqa: S101
    # Keep location, message and type. Drop "input" and "ctx": they echo back what the client
    # sent, which may include secrets, and can be very large.
    errors = [
        {"loc": list(error.get("loc", ())), "msg": error.get("msg"), "type": error.get("type")}
        for error in exc.errors()
    ]
    return error_response(
        HTTPStatus.UNPROCESSABLE_ENTITY,
        "VALIDATION_ERROR",
        "The request is not valid.",
        {"errors": errors},
    )


async def handle_http_exception(_request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)  # noqa: S101
    status = HTTPStatus(exc.status_code)
    return error_response(
        exc.status_code,
        _CODE_BY_HTTP_STATUS.get(status, status.name),
        status.phrase,
        headers=dict(exc.headers) if exc.headers else None,
    )


async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
    logger.error("unhandled_exception", exc_info=exc)
    return error_response(
        HTTPStatus.INTERNAL_SERVER_ERROR, "INTERNAL_ERROR", AppError.default_message
    )


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, handle_app_error)
    app.add_exception_handler(RequestValidationError, handle_validation_error)
    app.add_exception_handler(StarletteHTTPException, handle_http_exception)
    app.add_exception_handler(Exception, handle_unexpected_error)
