"""LLM provider interface. Pages and services only ever see this protocol.

To swap Groq for another provider (OpenRouter, Gemini, Claude...), implement `LLMProvider`
and return it from `ai.service.provider_for`. Nothing else changes.
"""

from collections.abc import AsyncIterator
from typing import Any, Literal, Protocol, TypedDict

Tier = Literal["main", "fast"]
Kind = Literal["plan", "hacks", "alternatives", "chat", "weekly_summary"]


class Message(TypedDict):
    role: Literal["system", "user", "assistant"]
    content: str | list[dict[str, Any]]


class ProviderError(Exception):
    """The provider failed (network, auth, bad request). Callers fall back to rules."""


class RateLimited(ProviderError):  # noqa: N818
    """HTTP 429: free-tier limit reached."""

    def __init__(self, retry_after: float | None = None) -> None:
        super().__init__("rate limited")
        self.retry_after = retry_after


class LLMProvider(Protocol):
    name: str

    async def complete_json(self, *, kind: Kind, tier: Tier, system: str, user: str) -> str:
        """Return the model's reply: a JSON object as text."""
        ...

    def stream_text(self, *, tier: Tier, messages: list[Message]) -> AsyncIterator[str]:
        """Stream a plain-text conversational reply, chunk by chunk."""
        ...
