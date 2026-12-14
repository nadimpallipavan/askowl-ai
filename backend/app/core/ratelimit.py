"""Small in-memory rate limits (sliding window), shared by logins, password resets and the widget.

Each server process keeps its own counts, so with N workers the real limit is up to N times the
number set here; that's fine for slowing down guessing and spam. Counts reset when the app restarts.
"""

import threading
import time
from collections import deque

from fastapi import Request


def client_ip(request: Request) -> str:
    """The visitor's address. Behind Caddy (production), X-Forwarded-For holds the real address
    that Caddy saw; the app's port is not reachable from the internet, so it can't be faked."""
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    return request.client.host if request.client else "?"


class Limiter:
    def __init__(self, limit: int, seconds: float):
        self.limit, self.seconds = limit, seconds
        self._hits: dict[str, deque] = {}
        self._lock = threading.Lock()
        self._last_sweep = time.monotonic()

    def _trim(self, q: deque, now: float) -> None:
        while q and now - q[0] > self.seconds:
            q.popleft()

    def _sweep(self, now: float) -> None:
        if now - self._last_sweep < 300:
            return
        self._last_sweep = now
        for key in [k for k, q in self._hits.items() if not q or now - q[-1] > self.seconds]:
            del self._hits[key]

    def blocked(self, key: str) -> float:
        """Seconds until `key` may try again (0 = allowed). Doesn't count as a try."""
        now = time.monotonic()
        with self._lock:
            q = self._hits.get(key)
            if not q:
                return 0
            self._trim(q, now)
            return self.seconds - (now - q[0]) if len(q) >= self.limit else 0

    def hit(self, key: str) -> None:
        now = time.monotonic()
        with self._lock:
            self._sweep(now)
            q = self._hits.setdefault(key, deque())
            self._trim(q, now)
            q.append(now)

    def allow(self, key: str) -> bool:
        """Count a try and say whether it's within the limit."""
        if self.blocked(key):
            return False
        self.hit(key)
        return True

    def reset(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()


def wait_text(seconds: float) -> str:
    minutes = max(1, round(seconds / 60))
    return f"{minutes} minute{'s' if minutes > 1 else ''}"
