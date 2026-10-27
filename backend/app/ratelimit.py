"""Small sliding-window rate limiter (login, 2FA, OTP endpoints).

In-process memory is enough for the single API container in the MVP. When the API runs
more than one worker, swap the store for Valkey (already in the stack for the job queue).
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, status

from .config import get_settings

SWEEP_EVERY_S = 60


class RateLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._window: dict[str, int] = {}
        self._swept = time.monotonic()
        self._lock = threading.Lock()

    def _sweep(self, now: float) -> None:
        """Forget keys whose every hit has left its window, so one-off IPs and tokens cannot grow memory without bound."""
        self._swept = now
        for key in [k for k, q in self._hits.items() if not q or now - q[-1] > self._window.get(k, 0)]:
            del self._hits[key]
            self._window.pop(key, None)

    def hit(self, key: str, limit: int, window_s: int) -> None:
        now = time.monotonic()
        with self._lock:
            if now - self._swept > SWEEP_EVERY_S:
                self._sweep(now)
            self._window[key] = window_s
            q = self._hits[key]
            while q and now - q[0] > window_s:
                q.popleft()
            if len(q) >= limit:
                retry = int(window_s - (now - q[0])) + 1
                raise HTTPException(
                    status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"Too many attempts. Try again in {retry} seconds.",
                    headers={"Retry-After": str(retry)},
                )
            q.append(now)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()
            self._window.clear()


limiter = RateLimiter()


def client_ip(request: Request) -> str:
    # Behind a proxy the real client IP arrives in a header; without one those headers are the client's own words.
    if get_settings().trust_proxy_headers:
        for header in ("cf-connecting-ip", "x-forwarded-for"):
            value = request.headers.get(header)
            if value:
                return value.split(",")[0].strip()
    return request.client.host if request.client else "unknown"
