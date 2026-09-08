"""Request body size limit, enforced above the routing layer.

Why this is ASGI middleware and not a route dependency
------------------------------------------------------
FastAPI parses a request's form body *before* it solves route dependencies:
``fastapi.routing`` awaits ``request.form()`` and only then runs the
``Depends(...)`` chain. So a size check or rate limiter declared as a route
dependency runs **after** the upload has already been consumed. Starlette
streams file parts into a ``SpooledTemporaryFile`` that rolls over to disk once
it passes its in-memory threshold, and it applies ``max_part_size`` only to
non-file parts. The practical effect is that an unauthenticated client could
write an arbitrarily large file to the server's disk before any of the
application's own defences existed.

Middleware runs before the router, so the limit here genuinely precedes the
parser. Two layers of enforcement:

1. ``Content-Length``, when supplied, is validated and compared to the limit
   before the body is read at all. A malformed or negative value is rejected
   outright rather than being coerced.
2. When the header is absent (chunked transfer encoding), the body is counted
   as it streams and the request is aborted the moment it exceeds the limit,
   so a chunked upload cannot bypass step 1.
"""

from __future__ import annotations

import json
from typing import Any

from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.errors import ErrorCode

#: Methods that may legitimately carry a request body.
BODY_METHODS = frozenset({"POST", "PUT", "PATCH"})


class _BodyTooLarge(Exception):
    """Raised from the receive wrapper once the limit is passed."""


def _error_bytes(code: ErrorCode, message: str, details: dict[str, Any]) -> bytes:
    return json.dumps(
        {"error": {"code": str(code), "message": message, "details": details}}
    ).encode("utf-8")


class BodyLimitMiddleware:
    """Reject request bodies larger than ``max_bytes`` before they are parsed."""

    #: How far past the limit an over-sized body is read-and-discarded so the
    #: client can finish writing and actually receive the 413.
    DRAIN_MULTIPLIER = 4

    def __init__(self, app: ASGIApp, *, max_bytes: int, drain_cap: int | None = None) -> None:
        self.app = app
        self.max_bytes = max_bytes
        self.drain_cap = drain_cap if drain_cap is not None else max_bytes * self.DRAIN_MULTIPLIER

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("method", "").upper() not in BODY_METHODS:
            await self.app(scope, receive, send)
            return

        declared = Headers(scope=scope).get("content-length")
        if declared is not None:
            try:
                length = int(declared)
            except ValueError:
                await self._reject(
                    send,
                    400,
                    ErrorCode.VALIDATION_ERROR,
                    "Content-Length is not a valid integer.",
                    {},
                )
                return
            if length < 0:
                await self._reject(
                    send,
                    400,
                    ErrorCode.VALIDATION_ERROR,
                    "Content-Length must not be negative.",
                    {},
                )
                return
            if length > self.max_bytes:
                # Drain a bounded amount before answering. If the server simply
                # closed the socket mid-upload the client would see a connection
                # reset rather than the 413, and the user would get "network
                # error" instead of "file too large". Draining lets a modestly
                # oversized upload finish writing and read the real response.
                # The bytes are discarded as they arrive, never buffered, so
                # this costs socket reads only -- no memory and no disk. An
                # absurdly large body still gets cut off at the cap.
                await self._drain(receive, cap=self.drain_cap)
                await self._reject(
                    send,
                    413,
                    ErrorCode.REQUEST_TOO_LARGE,
                    "Request body is larger than the configured limit.",
                    {"limitBytes": self.max_bytes, "declaredBytes": length},
                )
                return

        received = 0
        started = False

        async def counting_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise _BodyTooLarge
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, counting_receive, tracking_send)
        except _BodyTooLarge:
            # Only safe to write our own response if the app has not begun one.
            #
            # Deliberately NOT drained here, unlike the Content-Length branch.
            # This path is only reached by a chunked upload, and the app has
            # already aborted mid-read, so continuing to pull from the same
            # stream can deadlock. Aborting is also the safer default: a client
            # that declines to declare its length gets no courtesy read. Real
            # browsers always send Content-Length for a file upload, so the
            # drained branch above is what a user-facing upload actually hits.
            if not started:
                await self._reject(
                    send,
                    413,
                    ErrorCode.REQUEST_TOO_LARGE,
                    "Request body is larger than the configured limit.",
                    {"limitBytes": self.max_bytes},
                )

    async def _drain(self, receive: Receive, *, cap: int) -> None:
        """Read and discard up to ``cap`` bytes of the request body.

        Bytes are dropped as they arrive, so this consumes no memory and no
        disk. It exists purely so the client can complete its write and read
        our response instead of hitting a connection reset.
        """
        drained = 0
        while drained < cap:
            message = await receive()
            if message["type"] != "http.request":
                return
            drained += len(message.get("body", b""))
            if not message.get("more_body", False):
                return

    async def _reject(
        self,
        send: Send,
        status: int,
        code: ErrorCode,
        message: str,
        details: dict[str, Any],
    ) -> None:
        body = _error_bytes(code, message, details)
        await send(
            {
                "type": "http.response.start",
                "status": status,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode("latin-1")),
                    (b"connection", b"close"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})
