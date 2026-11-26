"""Cache backends and stale-while-error fetching."""

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from clearair.cache import MemoryCache, UpstashCache, build_cache, get_or_fetch

pytestmark = pytest.mark.anyio

T = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


async def test_memory_cache_ttl_and_lru() -> None:
    clock = Clock()
    cache = MemoryCache(max_entries=2, clock=clock)
    await cache.set("a", "1", 10)
    await cache.set("b", "2", 10)
    assert await cache.get("a") == "1"  # touch a -> b is now least recent
    await cache.set("c", "3", 10)
    assert await cache.get("b") is None
    assert await cache.get("a") == "1"
    clock.now += 11
    assert await cache.get("a") is None


async def test_get_or_fetch_caches_then_serves_fresh() -> None:
    cache = MemoryCache()
    calls = 0

    async def fetch() -> str:
        nonlocal calls
        calls += 1
        return '{"x": 1}'

    first = await get_or_fetch(cache, "k", fetch, fresh_ttl=60, stale_ttl=600, now=T)
    second = await get_or_fetch(
        cache, "k", fetch, fresh_ttl=60, stale_ttl=600, now=T + timedelta(seconds=30)
    )
    assert calls == 1
    assert (first.data, second.data, second.stale) == ('{"x": 1}', '{"x": 1}', False)
    assert second.fetched_at == T


async def test_get_or_fetch_serves_stale_copy_when_refresh_fails() -> None:
    cache = MemoryCache()

    async def ok() -> str:
        return "old"

    async def boom() -> str:
        raise RuntimeError("upstream down")

    await get_or_fetch(cache, "k", ok, fresh_ttl=60, stale_ttl=600, now=T)
    result = await get_or_fetch(
        cache, "k", boom, fresh_ttl=60, stale_ttl=600, now=T + timedelta(minutes=5)
    )
    assert (result.data, result.stale, result.fetched_at) == ("old", True, T)


async def test_get_or_fetch_raises_when_nothing_cached() -> None:
    async def boom() -> str:
        raise RuntimeError("upstream down")

    with pytest.raises(RuntimeError):
        await get_or_fetch(MemoryCache(), "k", boom, fresh_ttl=60, stale_ttl=600, now=T)


async def test_get_or_fetch_ignores_corrupt_entries() -> None:
    cache = MemoryCache()
    await cache.set("k", "not json", 600)

    async def ok() -> str:
        return "new"

    assert (await get_or_fetch(cache, "k", ok, fresh_ttl=60, stale_ttl=600, now=T)).data == "new"


async def test_upstash_rest_commands_and_failures() -> None:
    sent: list[list[object]] = []
    store: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer tok"
        command = json.loads(request.content)
        sent.append(command)
        if command[0] == "SET":
            store[command[1]] = command[2]
            return httpx.Response(200, json={"result": "OK"})
        if command[0] == "GET":
            return httpx.Response(200, json={"result": store.get(command[1])})
        return httpx.Response(500)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        cache = UpstashCache(client, "https://example.upstash.io/", "tok")
        await cache.set("k", "v", 60)
        assert await cache.get("k") == "v"
        assert await cache.get("missing") is None
        assert sent[0] == ["SET", "k", "v", "EX", 60]

    def down(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    async with httpx.AsyncClient(transport=httpx.MockTransport(down)) as client:
        cache = UpstashCache(client, "https://example.upstash.io", "tok")
        assert await cache.get("k") is None  # failures behave like a miss
        await cache.set("k", "v", 60)  # and never raise


async def test_build_cache_picks_backend() -> None:
    async with httpx.AsyncClient() as client:
        assert isinstance(build_cache(client, None, None), MemoryCache)
        assert isinstance(build_cache(client, "https://x.upstash.io", "t"), UpstashCache)
