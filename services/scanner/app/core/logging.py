"""Structured logging and request-scoped context.

Every log line the service emits carries the id of the request that produced it,
so a user-visible failure ("request 6f1c… failed") can be traced through the
sync, the scan and the provider call that caused it without grepping timestamps.

Three pieces live here:

* a :class:`~contextvars.ContextVar` holding the current request id, plus a
  logging filter that copies it onto every record;
* :func:`configure_logging`, which installs one handler with a single-line
  key=value formatter (greppable, and cheap to read in a terminal);
* :class:`RequestContextMiddleware`, a pure-ASGI middleware that mints the id,
  echoes it in the ``X-Request-ID`` response header and logs one line per
  request.

**Redaction policy.** Credentials never reach a log line. :data:`SENSITIVE_KEYS`
is the deny-list; :func:`redact` applies it to any mapping (headers, query
parameters, structured context). Request and response **bodies are never
logged at all** — not for auth routes, not for anything else — because the OAuth
callback body carries an authorization code and the token response carries the
access token. Query strings are dropped from the access log for the auth routes
for the same reason (``?code=…&state=…``).
"""

from __future__ import annotations

import logging
import sys
import time
import uuid
from collections.abc import Iterable, Mapping, MutableMapping
from contextvars import ContextVar
from typing import Any

__all__ = [
    "REDACTED",
    "SENSITIVE_KEYS",
    "RequestContextMiddleware",
    "RequestIdFilter",
    "configure_logging",
    "current_request_id",
    "new_request_id",
    "redact",
    "set_request_id",
]

#: Placeholder written in place of a secret value.
REDACTED = "<redacted>"

#: Keys whose values are credentials or credential material. Compared
#: case-insensitively, after ``-``/``_`` are normalised away, so ``Set-Cookie``,
#: ``set_cookie`` and ``SET-COOKIE`` are all caught by one entry.
SENSITIVE_KEYS: frozenset[str] = frozenset(
    {
        "authorization",
        "proxyauthorization",
        "cookie",
        "setcookie",
        "clientsecret",
        "code",
        "accesstoken",
        "extendedtoken",
        "refreshtoken",
        "idtoken",
        "state",
        "token",
        "apikey",
        "xapikey",
        "tokenencryptionkey",
        "password",
    }
)

#: Path prefixes whose query strings may carry an OAuth code or state value.
_SECRET_QUERY_PREFIXES: tuple[str, ...] = ("/api/v1/auth",)

#: Header written back on every response.
REQUEST_ID_HEADER = "x-request-id"

_request_id: ContextVar[str] = ContextVar("request_id", default="-")

logger = logging.getLogger("app.request")


def _normalise(key: Any) -> str:
    return str(key).replace("-", "").replace("_", "").strip().lower()


def redact(values: Mapping[Any, Any] | Iterable[tuple[Any, Any]] | None) -> dict[str, str]:
    """Return a log-safe copy of ``values`` with every secret masked."""
    if values is None:
        return {}
    items = values.items() if isinstance(values, Mapping) else values
    safe: dict[str, str] = {}
    for key, value in items:
        safe[str(key)] = REDACTED if _normalise(key) in SENSITIVE_KEYS else str(value)
    return safe


def new_request_id() -> str:
    """Return a fresh request id."""
    return uuid.uuid4().hex


def current_request_id() -> str:
    """Return the id of the request being handled, or ``"-"`` outside one."""
    return _request_id.get()


def set_request_id(value: str) -> None:
    """Bind ``value`` as the current request id (used by background jobs)."""
    _request_id.set(value)


class RequestIdFilter(logging.Filter):
    """Copy the current request id onto every record as ``request_id``."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = current_request_id()
        return True


class KeyValueFormatter(logging.Formatter):
    """``time level logger request_id message`` on one line."""

    default_time_format = "%Y-%m-%dT%H:%M:%S"

    def format(self, record: logging.LogRecord) -> str:
        request_id = getattr(record, "request_id", "-")
        base = (
            f"{self.formatTime(record)} {record.levelname:<7} {record.name} "
            f"request_id={request_id} {record.getMessage()}"
        )
        if record.exc_info:
            base = f"{base}\n{self.formatException(record.exc_info)}"
        return base


def configure_logging(level: str = "INFO") -> None:
    """Install one stderr handler carrying the request-id filter.

    Idempotent: calling it again replaces the handler rather than stacking a
    second one, so an app reloaded in-process does not log every line twice.
    """
    root = logging.getLogger()
    for handler in list(root.handlers):
        if getattr(handler, "_purple_scanner", False):
            root.removeHandler(handler)

    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(KeyValueFormatter())
    handler.addFilter(RequestIdFilter())
    handler._purple_scanner = True  # type: ignore[attr-defined]

    root.addHandler(handler)
    root.setLevel(getattr(logging, str(level).upper(), logging.INFO))

    # uvicorn installs its own handlers; let them propagate to ours instead so
    # every line carries the request id.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uv = logging.getLogger(name)
        uv.handlers = []
        uv.propagate = True


def _loggable_path(path: str, query: bytes | str | None) -> str:
    """Return the path for the access log, dropping secret query strings."""
    if not query:
        return path
    if any(path.startswith(prefix) for prefix in _SECRET_QUERY_PREFIXES):
        return f"{path}?{REDACTED}"
    text = query.decode("latin-1") if isinstance(query, bytes) else str(query)
    pairs = []
    for chunk in text.split("&"):
        name, _, value = chunk.partition("=")
        pairs.append(f"{name}={REDACTED if _normalise(name) in SENSITIVE_KEYS else value}")
    return f"{path}?{'&'.join(pairs)}"


class RequestContextMiddleware:
    """Assign a request id, echo it, and log one line per request.

    Written as raw ASGI rather than ``BaseHTTPMiddleware`` so it never buffers a
    response body and never interferes with background tasks.
    """

    def __init__(self, app: Any, *, header: str = REQUEST_ID_HEADER) -> None:
        self.app = app
        self.header = header.lower()

    async def __call__(self, scope: MutableMapping[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        incoming = self._incoming_id(scope)
        request_id = incoming or new_request_id()
        token = _request_id.set(request_id)
        scope.setdefault("state", {})["request_id"] = request_id

        started = time.perf_counter()
        status_holder: dict[str, int] = {}

        async def send_wrapper(message: MutableMapping[str, Any]) -> None:
            if message["type"] == "http.response.start":
                status_holder["status"] = int(message["status"])
                headers = list(message.get("headers") or [])
                headers.append((self.header.encode("latin-1"), request_id.encode("latin-1")))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception:
            elapsed = (time.perf_counter() - started) * 1000.0
            logger.exception(
                "%s %s failed after %.1fms",
                scope.get("method", "?"),
                _loggable_path(str(scope.get("path", "")), scope.get("query_string")),
                elapsed,
            )
            raise
        else:
            elapsed = (time.perf_counter() - started) * 1000.0
            logger.info(
                "%s %s -> %s in %.1fms",
                scope.get("method", "?"),
                _loggable_path(str(scope.get("path", "")), scope.get("query_string")),
                status_holder.get("status", 0),
                elapsed,
            )
        finally:
            _request_id.reset(token)

    def _incoming_id(self, scope: MutableMapping[str, Any]) -> str | None:
        """Reuse a caller-supplied id, but only when it is short and printable.

        A proxy in front of the app usually sets one; accepting it keeps traces
        joined up. Anything unreasonable is discarded rather than echoed, since
        the value ends up in a response header.
        """
        for raw_key, raw_value in scope.get("headers") or []:
            if raw_key.decode("latin-1").lower() != self.header:
                continue
            value = raw_value.decode("latin-1").strip()
            if value and len(value) <= 64 and value.isascii() and value.isprintable():
                return value
        return None
