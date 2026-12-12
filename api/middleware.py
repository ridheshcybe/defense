"""Request logging (with request id), sliding-window rate limiting, and a TTL cache."""
from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
import uuid
from collections import OrderedDict, deque

from fastapi import FastAPI, Request

from api.errors import envelope

log = logging.getLogger("sentinelfusion.api")

RATE_LIMIT = 120  # requests
RATE_WINDOW_S = 60.0


class RateLimiter:
    def __init__(self, limit: int = RATE_LIMIT, window_s: float = RATE_WINDOW_S):
        self.limit, self.window = limit, window_s
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def check(self, key: str, now: float | None = None) -> float | None:
        """Record a hit. Returns None if allowed, else seconds until a slot frees."""
        now = time.monotonic() if now is None else now
        with self._lock:
            q = self._hits.setdefault(key, deque())
            while q and q[0] <= now - self.window:
                q.popleft()
            if len(q) >= self.limit:
                return max(0.0, q[0] + self.window - now)
            q.append(now)
            return None


class TTLCache:
    def __init__(self, maxsize: int = 512, ttl_s: float = 300.0):
        self.maxsize, self.ttl = maxsize, ttl_s
        self._d: OrderedDict[str, tuple[float, object]] = OrderedDict()
        self._lock = threading.Lock()

    @staticmethod
    def key(obj) -> str:
        return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()

    def get(self, k: str):
        with self._lock:
            item = self._d.get(k)
            if item is None or item[0] < time.monotonic():
                self._d.pop(k, None)
                return None
            self._d.move_to_end(k)
            return item[1]

    def set(self, k: str, v) -> None:
        with self._lock:
            self._d[k] = (time.monotonic() + self.ttl, v)
            self._d.move_to_end(k)
            while len(self._d) > self.maxsize:
                self._d.popitem(last=False)


def _client_key(request: Request) -> str:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return "tok:" + hashlib.sha256(auth[7:].encode()).hexdigest()[:16]
    return "ip:" + (request.client.host if request.client else "unknown")


def install(app: FastAPI, limiter: RateLimiter | None = None) -> None:
    app.state.limiter = limiter or RateLimiter()

    @app.middleware("http")
    async def _mw(request: Request, call_next):
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        t = time.perf_counter()
        if request.url.path.startswith("/api/") and request.url.path != "/api/health":
            wait = app.state.limiter.check(_client_key(request))
            if wait is not None:
                resp = envelope(429, "rate_limited", "Too many requests", {"Retry-After": str(int(wait) + 1)})
                resp.headers["X-Request-ID"] = rid
                log.warning("rid=%s %s %s -> 429", rid, request.method, request.url.path)
                return resp
        response = await call_next(request)
        response.headers["X-Request-ID"] = rid
        log.info(
            "rid=%s %s %s -> %s %.1fms",
            rid, request.method, request.url.path, response.status_code, (time.perf_counter() - t) * 1000,
        )
        return response
