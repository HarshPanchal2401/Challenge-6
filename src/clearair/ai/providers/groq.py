"""Groq and mock providers. Model names come from settings only (never hardcoded here)."""

import groq

from clearair.ai.provider import Kind, ProviderError, RateLimited, Tier
from clearair.config import Settings

TIMEOUT_S = 25.0
MAX_TOKENS = 3000


class GroqProvider:
    name = "groq"

    def __init__(self, settings: Settings) -> None:
        if not settings.ai_enabled or settings.groq_api_key is None:
            raise ProviderError("Groq is not configured")
        self._models: dict[Tier, str] = {
            "main": settings.groq_model_main or "",
            "fast": settings.groq_model_fast or "",
        }
        # max_retries=0: retries and the model fallback are handled by ai.service.
        self._client = groq.AsyncGroq(
            api_key=settings.groq_api_key.get_secret_value(), timeout=TIMEOUT_S, max_retries=0
        )

    async def complete_json(self, *, kind: Kind, tier: Tier, system: str, user: str) -> str:
        try:
            reply = await self._client.chat.completions.create(
                model=self._models[tier],
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                response_format={"type": "json_object"},
                temperature=0.3,
                max_tokens=MAX_TOKENS,
            )
        except groq.RateLimitError as exc:
            retry = exc.response.headers.get("retry-after")
            raise RateLimited(float(retry) if retry and retry.isdigit() else None) from exc
        except groq.APIError as exc:
            raise ProviderError(type(exc).__name__) from exc
        return reply.choices[0].message.content or ""
