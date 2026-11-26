"""Per-client throttle for AI routes: a sliding window kept in memory.

Free-tier LLM quotas are shared by every visitor, so each client gets a small allowance.
(On serverless this is per instance, which is still a useful brake; the response cache and the
429 fallback chain do the rest.)
"""

import time
from collections import defaultdict, deque
from collections.abc import Callable

from starlette.requests import Request


class Throttle:
    def __init__(
        self,
        limit: int = 20,
        window_s: float = 600.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._limit = limit
        self._window = window_s
        self._clock = clock
        self._hits: defaultdict[str, deque[float]] = defaultdict(deque)

    def allow(self, client: str) -> bool:
        now = self._clock()
        hits = self._hits[client]
        while hits and now - hits[0] > self._window:
            hits.popleft()
        if len(hits) >= self._limit:
            return False
        hits.append(now)
        if len(self._hits) > 5000:  # bound memory: drop idle clients
            for key in [k for k, v in self._hits.items() if not v or now - v[-1] > self._window]:
                del self._hits[key]
        return True


def client_id(request: Request) -> str:
    """Best-effort client address (Vercel and most proxies set X-Forwarded-For)."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    return request.client.host if request.client else "unknown"
