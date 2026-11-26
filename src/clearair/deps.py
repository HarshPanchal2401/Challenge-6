"""Shared request dependencies (overridable in tests via `app.dependency_overrides`)."""

from datetime import UTC, datetime

import httpx
from starlette.requests import Request

from clearair.ai.provider import LLMProvider
from clearair.ai.throttle import Throttle
from clearair.cache import Cache


def get_http(request: Request) -> httpx.AsyncClient:
    client: httpx.AsyncClient = request.app.state.http
    return client


def get_cache(request: Request) -> Cache:
    cache: Cache = request.app.state.cache
    return cache


def get_now() -> datetime:
    return datetime.now(UTC)


def get_provider(request: Request) -> LLMProvider | None:
    """The Groq provider, or None (rule-based planner) when AI is off or in mock mode."""
    provider: LLMProvider | None = request.app.state.provider
    return provider


def get_throttle(request: Request) -> Throttle:
    throttle: Throttle = request.app.state.throttle
    return throttle
