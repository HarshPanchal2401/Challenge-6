"""Google Gemini via its OpenAI-compatible endpoint (plain httpx, no extra SDK).

Model names come from settings only (never hardcoded here).
Docs: https://ai.google.dev/gemini-api/docs/openai
"""

import json
from collections.abc import AsyncIterator
from typing import Any, cast

import httpx

from clearair.ai.provider import Kind, Message, ProviderError, RateLimited, Tier
from clearair.config import Settings

BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
TIMEOUT_S = 30.0
MAX_TOKENS = 3000
CHAT_MAX_TOKENS = 2048


class GeminiProvider:
    name = "gemini"

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        if settings.gemini_api_key is None or not settings.gemini_model_main:
            raise ProviderError("Gemini is not configured")
        self._models: dict[Tier, str] = {
            "main": settings.gemini_model_main or "",
            "fast": settings.gemini_model_fast or settings.gemini_model_main or "",
        }
        self._effort = settings.gemini_reasoning_effort
        self._client = client or httpx.AsyncClient(
            base_url=BASE_URL,
            timeout=TIMEOUT_S,
            headers={"Authorization": f"Bearer {settings.gemini_api_key.get_secret_value()}"},
        )

    def _body(self, tier: Tier, messages: list[Message], **extra: Any) -> dict[str, Any]:
        body: dict[str, Any] = {"model": self._models[tier], "messages": messages, **extra}
        if self._effort:
            body["reasoning_effort"] = self._effort
        return body

    async def complete_json(self, *, kind: Kind, tier: Tier, system: str, user: str) -> str:
        messages: list[Message] = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        body = self._body(
            tier,
            messages,
            response_format={"type": "json_object"},
            temperature=0.3,
            max_tokens=MAX_TOKENS,
        )
        try:
            res = await self._client.post("/chat/completions", json=body)
        except httpx.HTTPError as exc:
            raise ProviderError(type(exc).__name__) from exc
        _check(res)
        try:
            return str(res.json()["choices"][0]["message"]["content"] or "")
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ProviderError("unexpected response shape") from exc

    async def complete_with_tools(
        self,
        *,
        tier: Tier,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Single OpenAI-compatible completion supporting function calling."""
        body = self._body(
            tier,
            cast(list[Message], messages),
            tools=tools,
            tool_choice="auto",
            temperature=0.4,
            max_tokens=CHAT_MAX_TOKENS,
        )
        try:
            res = await self._client.post("/chat/completions", json=body)
        except httpx.HTTPError as exc:
            raise ProviderError(type(exc).__name__) from exc
        _check(res)
        try:
            msg = res.json()["choices"][0]["message"]
            return dict(msg) if isinstance(msg, dict) else {}
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ProviderError("unexpected response shape") from exc

    async def stream_text(self, *, tier: Tier, messages: list[Message]) -> AsyncIterator[str]:
        body = self._body(tier, messages, temperature=0.2, max_tokens=CHAT_MAX_TOKENS, stream=True)
        try:
            async with self._client.stream("POST", "/chat/completions", json=body) as res:
                if res.status_code >= 400:
                    await res.aread()
                    _check(res)
                async for line in res.aiter_lines():
                    if text := _delta(line):
                        yield text
        except httpx.HTTPError as exc:
            raise ProviderError(type(exc).__name__) from exc


def _check(res: httpx.Response) -> None:
    """HTTP status -> our provider errors (429 keeps its retry-after hint)."""
    if res.status_code == 429:
        retry = res.headers.get("retry-after")
        raise RateLimited(float(retry) if retry and retry.isdigit() else None)
    if res.status_code >= 400:
        raise ProviderError(f"HTTP {res.status_code}")


def _delta(line: str) -> str | None:
    """Text from one server-sent-events line, or None."""
    if not line.startswith("data:"):
        return None
    data = line[5:].strip()
    if not data or data == "[DONE]":
        return None
    try:
        choices = json.loads(data).get("choices") or []
        content = (choices[0].get("delta") or {}).get("content") if choices else None
    except (ValueError, AttributeError):
        return None
    return content if isinstance(content, str) and content else None
