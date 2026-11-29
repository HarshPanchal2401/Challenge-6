"""Pluggable, best-effort cache: in-memory LRU locally, Upstash Redis (free tier) when configured.

Values are strings (callers store JSON). A cache failure must never break a page, so
backends swallow their own errors and behave like a miss.

`get_or_fetch` adds stale-while-error: entries are kept for `stale_ttl`, served fresh for
`fresh_ttl`, and when a refresh fails the stale copy is returned (flagged) instead of an
error. That keeps the app useful when an upstream API or rate limit is having a bad day.
"""

import json
import logging
import sqlite3
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

import httpx

log = logging.getLogger(__name__)


class Cache(Protocol):
    async def get(self, key: str) -> str | None: ...
    async def set(self, key: str, value: str, ttl_seconds: int) -> None: ...


class MemoryCache:
    """Per-process LRU with TTL. Fine for development and single-instance deployments."""

    def __init__(self, max_entries: int = 512, clock: Callable[[], float] = time.monotonic) -> None:
        self._data: OrderedDict[str, tuple[float, str]] = OrderedDict()
        self._max = max_entries
        self._clock = clock

    async def get(self, key: str) -> str | None:
        entry = self._data.get(key)
        if entry is None:
            return None
        expires_at, value = entry
        if self._clock() >= expires_at:
            del self._data[key]
            return None
        self._data.move_to_end(key)
        return value

    async def set(self, key: str, value: str, ttl_seconds: int) -> None:
        self._data[key] = (self._clock() + ttl_seconds, value)
        self._data.move_to_end(key)
        while len(self._data) > self._max:
            self._data.popitem(last=False)


class UpstashCache:
    """Upstash Redis via its REST API (https://upstash.com/docs/redis/features/restapi)."""

    def __init__(self, client: httpx.AsyncClient, url: str, token: str) -> None:
        self._client = client
        self._url = url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {token}"}

    async def _command(self, *args: str | int) -> object:
        try:
            response = await self._client.post(self._url, json=list(args), headers=self._headers)
            response.raise_for_status()
            return response.json().get("result")
        except (httpx.HTTPError, ValueError, AttributeError) as exc:
            log.warning("Upstash %s failed: %s", args[0], exc)
            return None

    async def get(self, key: str) -> str | None:
        result = await self._command("GET", key)
        return result if isinstance(result, str) else None

    async def set(self, key: str, value: str, ttl_seconds: int) -> None:
        await self._command("SET", key, value, "EX", ttl_seconds)


@dataclass(frozen=True, slots=True)
class Fetched:
    data: str  # JSON payload
    fetched_at: datetime
    stale: bool = False


async def get_or_fetch(
    cache: Cache,
    key: str,
    fetch: Callable[[], Awaitable[str]],
    *,
    fresh_ttl: int,
    stale_ttl: int,
    now: datetime | None = None,
) -> Fetched:
    """Return a fresh cached value, else fetch; on fetch failure fall back to a stale copy.

    Raises the fetch error only when there is nothing cached at all.
    """
    now = now or datetime.now(UTC)
    cached: Fetched | None = None
    raw = await cache.get(key)
    if raw is not None:
        try:
            envelope = json.loads(raw)
            cached = Fetched(envelope["data"], datetime.fromisoformat(envelope["fetched_at"]))
        except (ValueError, KeyError, TypeError):
            log.warning("Discarding corrupt cache entry %s", key)
    if cached is not None and (now - cached.fetched_at).total_seconds() < fresh_ttl:
        return cached

    try:
        data = await fetch()
    except Exception:
        if cached is not None:
            log.warning("Refresh of %s failed; serving stale copy", key, exc_info=True)
            return Fetched(cached.data, cached.fetched_at, stale=True)
        raise

    envelope_out = json.dumps({"data": data, "fetched_at": now.isoformat()})
    await cache.set(key, envelope_out, stale_ttl)
    return Fetched(data, now)


class SQLiteCache:
    """Two-tier cache: fast in-memory LRU backed by persistent SQLite on disk."""

    def __init__(self, db_path: Path, max_entries: int = 512) -> None:
        self._mem = MemoryCache(max_entries=max_entries)
        self._db_path = db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, value TEXT NOT NULL, expires_at REAL NOT NULL)"
        )
        self._conn.commit()

    async def get(self, key: str) -> str | None:
        if (hit := await self._mem.get(key)) is not None:
            return hit
        try:
            row = self._conn.execute(
                "SELECT value, expires_at FROM cache WHERE key = ?", (key,)
            ).fetchone()
            if row is None:
                return None
            value, expires_at = row
            now = time.time()
            if now >= expires_at:
                self._conn.execute("DELETE FROM cache WHERE key = ?", (key,))
                self._conn.commit()
                return None
            await self._mem.set(key, value, max(1, int(expires_at - now)))
            return str(value)
        except sqlite3.Error as exc:
            log.warning("SQLiteCache get failed: %s", exc)
            return None

    async def set(self, key: str, value: str, ttl_seconds: int) -> None:
        await self._mem.set(key, value, ttl_seconds)
        try:
            expires_at = time.time() + ttl_seconds
            self._conn.execute(
                "INSERT OR REPLACE INTO cache (key, value, expires_at) VALUES (?, ?, ?)",
                (key, value, expires_at),
            )
            self._conn.commit()
        except sqlite3.Error as exc:
            log.warning("SQLiteCache set failed: %s", exc)


def build_cache(
    client: httpx.AsyncClient,
    url: str | None,
    token: str | None,
    persist_path: Path | None = None,
) -> Cache:
    if url and token:
        log.info("Using Upstash Redis cache")
        return UpstashCache(client, url, token)
    if persist_path is not None:
        log.info("Using persistent SQLite cache at %s", persist_path)
        return SQLiteCache(persist_path)
    return MemoryCache()
