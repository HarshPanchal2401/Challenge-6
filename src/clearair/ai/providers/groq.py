"""Groq and mock providers. Model names come from settings only (never hardcoded here)."""

from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from typing import Any, Literal, cast

import groq
from groq.types.chat import ChatCompletionMessageParam

from clearair.ai.provider import Kind, Message, ProviderError, RateLimited, Tier
from clearair.config import Settings

TIMEOUT_S = 25.0
MAX_TOKENS = 3000
CHAT_MAX_TOKENS = 1500
Effort = Literal["none", "default", "low", "medium", "high"]


class GroqProvider:
    name = "groq"

    def __init__(self, settings: Settings) -> None:
        if settings.groq_api_key is None or not settings.groq_model_main:
            raise ProviderError("Groq is not configured")
        self._models: dict[Tier, str] = {
            "main": settings.groq_model_main or "",
            "fast": settings.groq_model_fast or "",
        }
        effort = settings.groq_reasoning_effort
        self._effort: Any = cast(Effort, effort) if effort else groq.omit
        # max_retries=0: retries and the model fallback are handled by ai.service.
        self._client = groq.AsyncGroq(
            api_key=settings.groq_api_key.get_secret_value(), timeout=TIMEOUT_S, max_retries=0
        )

    async def complete_json(self, *, kind: Kind, tier: Tier, system: str, user: str) -> str:
        with _mapped_errors():
            reply = await self._client.chat.completions.create(
                model=self._models[tier],
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                response_format={"type": "json_object"},
                temperature=0.3,
                max_tokens=MAX_TOKENS,
                reasoning_effort=self._effort,
            )
        return reply.choices[0].message.content or ""

    async def complete_with_tools(
        self,
        *,
        tier: Tier,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Single completion supporting OpenAI-style function calling."""
        with _mapped_errors():
            reply = await self._client.chat.completions.create(
                model=self._models[tier],
                messages=cast(list[ChatCompletionMessageParam], messages),
                tools=cast(Any, tools),
                tool_choice="auto",
                temperature=0.4,
                max_tokens=CHAT_MAX_TOKENS,
                reasoning_effort=self._effort,
            )
        msg = reply.choices[0].message
        tool_calls = [
            {
                "id": tc.id,
                "type": "function",
                "function": {"name": tc.function.name, "arguments": tc.function.arguments},
            }
            for tc in (msg.tool_calls or [])
        ]
        return {"role": "assistant", "content": msg.content or "", "tool_calls": tool_calls}

    async def stream_text(self, *, tier: Tier, messages: list[Message]) -> AsyncIterator[str]:
        with _mapped_errors():
            stream = await self._client.chat.completions.create(
                model=self._models[tier],
                messages=cast(list[ChatCompletionMessageParam], messages),
                temperature=0.5,
                max_tokens=CHAT_MAX_TOKENS,
                reasoning_effort=self._effort,
                stream=True,
            )
            async for chunk in stream:
                if chunk.choices and (text := chunk.choices[0].delta.content):
                    yield text


@contextmanager
def _mapped_errors() -> Iterator[None]:
    """Groq SDK errors -> our provider errors (429 keeps its retry-after hint)."""
    try:
        yield
    except groq.RateLimitError as exc:
        retry = exc.response.headers.get("retry-after")
        raise RateLimited(float(retry) if retry and retry.isdigit() else None) from exc
    except groq.APIError as exc:
        raise ProviderError(type(exc).__name__) from exc
