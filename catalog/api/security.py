"""Cross-cutting HTTP concerns: request id, access log, security headers, rate limit.

Implemented as a pure ASGI middleware: Starlette's BaseHTTPMiddleware costs
noticeably more per request (measured ~30% throughput on the search endpoint).
"""

from __future__ import annotations

import logging
import re
import threading
import time
import uuid
from typing import Dict, Optional, Tuple

from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

log = logging.getLogger("catalog.access")

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
    "Cross-Origin-Opener-Policy": "same-origin",
}
# JSON responses never need to load anything: lock them down completely.
API_CSP = "default-src 'none'; frame-ancestors 'none'"


class FixedWindowRateLimiter:
    """Per-key request counter over fixed one-minute windows, bounded in memory.

    In-process limits are per worker and per replica: they protect a single
    instance from abuse. Global limits belong at the edge (CDN, ingress, WAF).
    """

    def __init__(self, limit_per_minute: int, max_keys: int = 50_000):
        self.limit = limit_per_minute
        self._max_keys = max_keys
        self._windows: Dict[str, Tuple[int, int]] = {}  # key -> (window, count)
        self._lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        return self.limit > 0

    def hit(self, key: str, now: Optional[float] = None) -> Tuple[bool, int]:
        """Count one request. Returns (allowed, seconds until the window resets)."""
        now = time.time() if now is None else now
        window = int(now // 60)
        retry_after = 60 - int(now % 60)
        with self._lock:
            current, count = self._windows.get(key, (window, 0))
            if current != window:
                current, count = window, 0
            count += 1
            self._windows[key] = (current, count)
            if len(self._windows) > self._max_keys:
                # Drop keys from older windows; if still full, drop the oldest inserted
                self._windows = {k: v for k, v in self._windows.items() if v[0] == window}
                while len(self._windows) > self._max_keys:
                    self._windows.pop(next(iter(self._windows)))
        return count <= self.limit, retry_after


class HttpGuardMiddleware:
    """Request id, security headers, per-client rate limit and one access-log line."""

    def __init__(self, app: ASGIApp, limiter: FixedWindowRateLimiter):
        self.app = app
        self.limiter = limiter

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = ""
        for name, value in scope.get("headers", []):
            if name == b"x-request-id":
                incoming = value.decode("latin-1")
                break
        request_id = incoming if _REQUEST_ID_RE.fullmatch(incoming) else uuid.uuid4().hex
        scope.setdefault("state", {})["request_id"] = request_id  # read via request.state

        path: str = scope["path"]
        is_api = path.startswith("/api/")
        client = scope["client"][0] if scope.get("client") else "unknown"
        started = time.perf_counter()
        status = {"code": 500}

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
                headers = MutableHeaders(scope=message)
                for header, value in SECURITY_HEADERS.items():
                    headers.setdefault(header, value)
                if is_api:
                    headers.setdefault("Content-Security-Policy", API_CSP)
                headers["X-Request-ID"] = request_id
            await send(message)

        try:
            if is_api and self.limiter.enabled:
                allowed, retry_after = self.limiter.hit(client)
                if not allowed:
                    response = JSONResponse(
                        status_code=429,
                        content={"detail": "Rate limit exceeded", "request_id": request_id},
                        headers={"Retry-After": str(retry_after)},
                    )
                    await response(scope, receive, send_with_headers)
                    return
            await self.app(scope, receive, send_with_headers)
        finally:
            if log.isEnabledFor(logging.INFO):
                log.info(
                    "%s %s %s %.1fms client=%s rid=%s",
                    scope["method"],
                    path,
                    status["code"],
                    (time.perf_counter() - started) * 1000,
                    client,
                    request_id,
                )
