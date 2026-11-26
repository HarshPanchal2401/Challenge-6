"""Shared request dependencies (overridable in tests via `app.dependency_overrides`)."""

from datetime import UTC, datetime

import httpx
from starlette.requests import Request

from clearair.cache import Cache


def get_http(request: Request) -> httpx.AsyncClient:
    client: httpx.AsyncClient = request.app.state.http
    return client


def get_cache(request: Request) -> Cache:
    cache: Cache = request.app.state.cache
    return cache


def get_now() -> datetime:
    return datetime.now(UTC)
