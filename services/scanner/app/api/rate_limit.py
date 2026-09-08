"""In-process token-bucket rate limiting for the expensive routes.

The scan, sync, CSV-upload and OAuth routes each cost real money or real time -
a scan can hold a database connection for minutes and a sync can hammer Upstox
into rate-limiting the whole account. A small bucket in front of them turns an
accidental double-click (or a runaway retry loop in a browser tab) into a clean
``429 RATE_LIMITED`` with a ``Retry-After`` header instead of a pile-up.

Algorithm: one token bucket per ``(bucket, client)`` pair. The bucket holds
``limit`` tokens, refills continuously at ``limit / 60`` tokens per second and
each request costs one token. That allows a short burst up to the per-minute
limit and then paces requests, which is what a human clicking a button wants.

.. warning::

   **This limiter is per-process.** Every uvicorn/Gunicorn worker keeps its own
   buckets, so running N workers multiplies the effective limit by N, and a
   restart forgets every bucket. That is a deliberate trade for a single-user
   tool with no Redis. Behind multiple workers - or behind more than one
   instance - the counters must move to a shared store (Redis, or a small
   PostgreSQL table) before the limits mean anything.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from fastapi import Depends, Request

from app.api.exception_handlers import RETRY_AFTER_KEY
from app.core.config import Settings, get_settings
from app.core.errors import ErrorCode, RateLimitedError

__all__ = [
    "RateLimiter",
    "analysis_rate_limit",
    "auth_rate_limit",
    "csv_rate_limit",
    "limiter",
    "rate_limit",
    "reset_rate_limits",
    "scan_rate_limit",
    "sync_rate_limit",
]

#: Buckets idle for longer than this are dropped, so the dict cannot grow
#: without bound when many client addresses are seen.
_IDLE_EVICTION_SECONDS = 900.0


@dataclass
class _Bucket:
    tokens: float
    updated_at: float


@dataclass
class RateLimiter:
    """Token buckets keyed by ``(bucket, client)``.

    Thread-safe: FastAPI runs sync endpoints on a worker thread pool, so two
    requests can reach ``allow`` at the same instant.
    """

    _buckets: dict[tuple[str, str], _Bucket] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def allow(self, bucket: str, client: str, limit: int, *, now: float | None = None) -> float:
        """Consume one token. Returns the seconds to wait, ``0.0`` when allowed.

        A ``limit`` of zero or less disables the bucket entirely (used to turn
        limiting off in a test or a trusted deployment).
        """
        if limit <= 0:
            return 0.0
        moment = time.monotonic() if now is None else now
        refill_per_second = limit / 60.0
        key = (bucket, client)

        with self._lock:
            self._evict(moment)
            entry = self._buckets.get(key)
            if entry is None:
                entry = _Bucket(tokens=float(limit), updated_at=moment)
                self._buckets[key] = entry
            else:
                elapsed = max(0.0, moment - entry.updated_at)
                entry.tokens = min(float(limit), entry.tokens + elapsed * refill_per_second)
                entry.updated_at = moment

            if entry.tokens >= 1.0:
                entry.tokens -= 1.0
                return 0.0
            return max(0.0, (1.0 - entry.tokens) / refill_per_second)

    def reset(self) -> None:
        """Forget every bucket (used between tests)."""
        with self._lock:
            self._buckets.clear()

    def _evict(self, now: float) -> None:
        if len(self._buckets) < 512:
            return
        stale = [
            key
            for key, entry in self._buckets.items()
            if now - entry.updated_at > _IDLE_EVICTION_SECONDS
        ]
        for key in stale:
            del self._buckets[key]


#: The process-wide limiter. Exposed so tests can reset it.
limiter = RateLimiter()


def reset_rate_limits() -> None:
    """Drop every bucket in the process-wide limiter."""
    limiter.reset()


def _client_key(request: Request) -> str:
    """Identify the caller.

    The scanner is a single-user tool with no accounts, so the peer address is
    the only identity available. ``X-Forwarded-For`` is deliberately **not**
    trusted: it is trivially spoofable and would let one client mint unlimited
    identities.
    """
    client = request.client
    return client.host if client and client.host else "unknown"


def rate_limit(bucket: str, limit_of: Callable[[Settings], int]) -> Callable[..., None]:
    """Build a dependency limiting ``bucket`` to ``limit_of(settings)`` per minute."""

    def dependency(
        request: Request,
        settings: Settings = Depends(get_settings),
    ) -> None:
        limit = int(limit_of(settings))
        wait = limiter.allow(bucket, _client_key(request), limit)
        if wait <= 0.0:
            return
        retry_after = max(1, int(wait) + 1)
        raise RateLimitedError(
            f"Too many {bucket} requests. The limit is {limit} per minute; "
            f"try again in {retry_after}s.",
            code=ErrorCode.RATE_LIMITED,
            details={
                "bucket": bucket,
                "limitPerMinute": limit,
                RETRY_AFTER_KEY: retry_after,
            },
        )

    return dependency


#: The limited surfaces. ``csv`` and ``analysis`` share the scan budget
#: deliberately - all three run indicator maths over the same CPU, and the
#: analyser additionally syncs candles on demand.
scan_rate_limit = rate_limit("scan", lambda s: s.rate_limit_scan_per_minute)
csv_rate_limit = rate_limit("csv", lambda s: s.rate_limit_scan_per_minute)
analysis_rate_limit = rate_limit("analysis", lambda s: s.rate_limit_scan_per_minute)
sync_rate_limit = rate_limit("sync", lambda s: s.rate_limit_sync_per_minute)
auth_rate_limit = rate_limit("auth", lambda s: s.rate_limit_auth_per_minute)
