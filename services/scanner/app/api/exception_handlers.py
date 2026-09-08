"""One rendering of every failure, in one shape.

The API answers **every** error - deliberate or not - with exactly::

    {"error": {"code": "...", "message": "...", "details": {}}}

so the frontend has a single branch to write. Four handlers cover the whole
surface:

* :func:`app_error_handler` - the deliberate failures (:class:`AppError` and its
  subclasses), rendered with their own status code and stable machine code.
* :func:`validation_error_handler` - FastAPI request validation, rendered as
  ``422 VALIDATION_ERROR`` with per-field details.
* :func:`http_exception_handler` - Starlette's own ``404``/``405``/etc, which
  would otherwise escape as ``{"detail": ...}``.
* :func:`unhandled_error_handler` - anything unforeseen, rendered as a generic
  ``500 INTERNAL_ERROR``.

**Nothing internal ever reaches the client.** A traceback, a SQL statement, a
provider payload or a token would identify our bugs and leak our secrets, so the
catch-all logs the traceback server-side (carrying the request id, see
:mod:`app.core.logging`) and returns a fixed sentence.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.errors import AppError, ErrorCode, ProviderError
from app.core.logging import REQUEST_ID_HEADER, set_request_id

__all__ = [
    "app_error_handler",
    "error_payload",
    "http_exception_handler",
    "install_exception_handlers",
    "unhandled_error_handler",
    "validation_error_handler",
]

logger = logging.getLogger(__name__)

#: Message returned for any failure we did not anticipate.
GENERIC_INTERNAL_MESSAGE = (
    "The scanner hit an unexpected internal error. The details were logged on the server."
)

#: ``details`` key carrying the number of seconds a client should wait.
RETRY_AFTER_KEY = "retryAfterSeconds"

#: Status codes that are not application failures but still need the envelope.
_HTTP_STATUS_CODES: dict[int, ErrorCode] = {
    400: ErrorCode.VALIDATION_ERROR,
    401: ErrorCode.UPSTOX_NOT_CONNECTED,
    403: ErrorCode.UPSTOX_NOT_CONNECTED,
    404: ErrorCode.NOT_FOUND,
    405: ErrorCode.NOT_FOUND,
    409: ErrorCode.CONFLICT,
    413: ErrorCode.CSV_TOO_LARGE,
    422: ErrorCode.VALIDATION_ERROR,
    429: ErrorCode.RATE_LIMITED,
}


def error_payload(code: str, message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build the one and only error envelope."""
    return {"error": {"code": str(code), "message": message, "details": details or {}}}


def _retry_after_headers(exc: AppError) -> dict[str, str]:
    """Return a ``Retry-After`` header when the error carries a wait hint."""
    seconds = exc.details.get(RETRY_AFTER_KEY)
    if seconds is None and isinstance(exc, ProviderError):
        seconds = exc.retry_after
    if seconds is None:
        return {}
    try:
        value = max(0, round(float(seconds)))
    except (TypeError, ValueError):  # pragma: no cover - defensive
        return {}
    return {"Retry-After": str(value)}


async def app_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """Render a deliberate :class:`AppError`."""
    if not isinstance(exc, AppError):  # pragma: no cover - registered for AppError only
        return await unhandled_error_handler(request, exc)
    if exc.status_code >= 500:
        logger.error("%s %s -> %s: %s", request.method, request.url.path, exc.code, exc.message)
    else:
        logger.info("%s %s -> %s", request.method, request.url.path, exc.code)
    return JSONResponse(
        status_code=exc.status_code,
        content=exc.to_payload(),
        headers=_retry_after_headers(exc) or None,
    )


def _field_errors(exc: RequestValidationError) -> list[dict[str, Any]]:
    """Flatten pydantic's error list into JSON-safe field diagnostics.

    ``exc.errors()`` can carry exception objects in ``ctx``; everything is
    coerced to ``str`` so the response is always serialisable, and the raw input
    is dropped so an oversized or secret value cannot be echoed back.
    """
    fields: list[dict[str, Any]] = []
    for item in exc.errors():
        location = ".".join(str(part) for part in item.get("loc", ()) if part != "body")
        fields.append(
            {
                "field": location or "body",
                "message": str(item.get("msg", "Invalid value.")),
                "type": str(item.get("type", "value_error")),
            }
        )
    return fields


async def validation_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """Render a request-validation failure as ``422 VALIDATION_ERROR``."""
    if not isinstance(exc, RequestValidationError):  # pragma: no cover - defensive
        return await unhandled_error_handler(request, exc)
    fields = _field_errors(exc)
    logger.info(
        "%s %s -> VALIDATION_ERROR (%d field(s))",
        request.method,
        request.url.path,
        len(fields),
    )
    return JSONResponse(
        status_code=422,
        content=error_payload(
            ErrorCode.VALIDATION_ERROR,
            "The request body or query string is not valid.",
            {"fields": fields},
        ),
    )


async def http_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Render Starlette's own HTTP errors (unknown route, wrong method)."""
    if not isinstance(exc, StarletteHTTPException):  # pragma: no cover - defensive
        return await unhandled_error_handler(request, exc)
    status = int(exc.status_code)
    code = _HTTP_STATUS_CODES.get(
        status, ErrorCode.INTERNAL_ERROR if status >= 500 else ErrorCode.VALIDATION_ERROR
    )
    detail = exc.detail if isinstance(exc.detail, str) and exc.detail else "Request failed."
    headers = dict(exc.headers or {})
    return JSONResponse(
        status_code=status,
        content=error_payload(code, detail),
        headers=headers or None,
    )


async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """Render anything unforeseen as a generic ``500``, logging the traceback.

    This handler runs *outside* the request-context middleware (Starlette puts
    the server-error handler at the very top of the stack), so the request id is
    read back out of the ASGI scope and re-bound by hand - otherwise the one log
    line an operator most needs to correlate would be the one without an id.
    """
    request_id = str(request.scope.get("state", {}).get("request_id") or "")
    if request_id:
        set_request_id(request_id)
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content=error_payload(ErrorCode.INTERNAL_ERROR, GENERIC_INTERNAL_MESSAGE),
        headers={REQUEST_ID_HEADER: request_id} if request_id else None,
    )


def install_exception_handlers(app: FastAPI) -> None:
    """Register all four handlers on ``app``."""
    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(Exception, unhandled_error_handler)
