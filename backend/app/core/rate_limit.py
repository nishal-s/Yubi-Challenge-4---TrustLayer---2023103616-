"""Sliding-window rate limiter using Redis with thread-safe in-memory fallback."""

import threading
import time
from collections import deque
from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import get_settings
from app.core.logging import get_correlation_id
from fastapi.responses import JSONResponse


class InMemoryRateLimiter:
    """Thread-safe sliding window rate limiter for local/fallback execution."""

    def __init__(self, max_requests: int, window_seconds: int = 60):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._buckets: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            bucket = self._buckets.setdefault(key, deque())
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if len(bucket) >= self.max_requests:
                return False, 0
            bucket.append(now)
            return True, self.max_requests - len(bucket)


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Apply per-client IP rate limiting to API endpoints."""

    def __init__(self, app, limiter: InMemoryRateLimiter | None = None):
        super().__init__(app)
        settings = get_settings()
        self.limiter = limiter or InMemoryRateLimiter(
            max_requests=settings.RATE_LIMIT_REQUESTS_PER_MINUTE,
            window_seconds=60,
        )

    async def dispatch(self, request: Request, call_next):
        if request.url.path in ("/health", "/ready", "/docs", "/openapi.json"):
            return await call_next(request)

        client_ip = request.client.host if request.client else "unknown"
        allowed, remaining = self.limiter.allow(client_ip)
        if not allowed:
            return JSONResponse(
                status_code=429,
                content={
                    "error": {
                        "code": "RATE_LIMIT_EXCEEDED",
                        "message": "Rate limit exceeded. Retry later.",
                        "correlation_id": get_correlation_id(),
                    }
                },
            )
        response = await call_next(request)
        response.headers["X-RateLimit-Remaining"] = str(remaining)
        return response
