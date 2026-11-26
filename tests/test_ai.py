"""AI layer with fake providers: validation, ref-dropping, 429 chain, retries, cache, throttle."""

import json
from typing import Any

import pytest

from clearair.ai import service as ai
from clearair.ai.provider import Kind, ProviderError, RateLimited, Tier
from clearair.ai.providers import MockProvider
from clearair.ai.throttle import Throttle
from clearair.air.summary import summarize
from clearair.cache import MemoryCache
from clearair.config import Settings
from clearair.i18n import translator
from clearair.impact.scenarios import Context, compute_impacts, context_for
from clearair.profile import Profile
from tests.fakes import NOW
from tests.test_impact import FULL_PROFILE
from tests.test_summary import fixture_forecast

t = translator("en")


@pytest.fixture(scope="module")
def ctx() -> Context:
    forecast = fixture_forecast("delhi")
    summary = summarize(forecast, NOW, fetched_at=NOW)
    return context_for(Profile.model_validate(FULL_PROFILE), forecast, summary, "IN")


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    async def instant(_: float) -> None:
        return None

    monkeypatch.setattr(ai.asyncio, "sleep", instant)


class Scripted:
    """Provider that replays a list of replies/exceptions and records the calls."""

    name = "scripted"

    def __init__(self, *script: str | Exception) -> None:
        self.script = list(script)
        self.calls: list[dict[str, Any]] = []

    async def complete_json(self, *, kind: Kind, tier: Tier, system: str, user: str) -> str:
        self.calls.append({"kind": kind, "tier": tier, "user": user, "system": system})
        step = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        if isinstance(step, Exception):
            raise step
        return step


async def run(ctx: Context, provider: Scripted | MockProvider | None, kind: Kind = "hacks"):
    return await ai.generate(kind, ctx, compute_impacts(ctx), t, "en", provider, MemoryCache())


@pytest.mark.anyio
async def test_no_provider_uses_rule_based_planner(ctx: Context) -> None:
    for kind in ("plan", "hacks", "alternatives"):
        result = await run(ctx, None, kind)
        assert result.source == "rules" and not result.busy


@pytest.mark.anyio
async def test_mock_provider_output_is_validated_and_unknown_refs_dropped(ctx: Context) -> None:
    result = await run(ctx, MockProvider(), "plan")
    assert result.source == "ai"
    assert all(b.impact_ref is None for b in result.output.time_blocks)  # "not_a_real_id" dropped


@pytest.mark.anyio
async def test_known_refs_are_kept(ctx: Context) -> None:
    ref = compute_impacts(ctx)[0].id
    reply = json.dumps(
        {
            "hacks": [
                {
                    "title": "x",
                    "tier": "free",
                    "steps": ["a"],
                    "estimatedCost": "Free",
                    "impactRef": ref,
                }
            ]
        }
    )
    result = await run(ctx, Scripted(reply))
    assert result.output.hacks[0].impact_ref == ref


@pytest.mark.anyio
async def test_prompt_has_no_names_and_only_counts_and_flags(ctx: Context) -> None:
    provider = Scripted(json.dumps({"hacks": []}), "{}")
    await run(ctx, provider)
    user = json.loads(provider.calls[0]["user"])
    assert set(user["household"]) == {"household", "home", "lifestyle"}
    assert user["household"]["household"] == {
        "adults": 2,
        "children": 1,
        "elderly": 0,
        "conditions": ["asthma"],
    }
    assert (
        "numbers" in provider.calls[0]["system"].lower()
        or "impactRef" in provider.calls[0]["system"]
    )


@pytest.mark.anyio
async def test_rate_limit_retries_once_then_succeeds(ctx: Context) -> None:
    good = MockProvider()
    reply = await good.complete_json(kind="hacks", tier="main", system="", user="")
    provider = Scripted(RateLimited(1), reply)
    result = await run(ctx, provider)
    assert result.source == "ai" and not result.busy
    assert [c["tier"] for c in provider.calls] == ["main", "main"]


@pytest.mark.anyio
async def test_persistent_rate_limit_tries_fast_model_then_rules_and_flags_busy(
    ctx: Context,
) -> None:
    provider = Scripted(RateLimited(None))
    result = await run(ctx, provider)
    assert result.source == "rules" and result.busy
    assert {c["tier"] for c in provider.calls} == {"main", "fast"}
    assert len(provider.calls) == 4  # each tier: first attempt + one retry


@pytest.mark.anyio
async def test_rate_limited_main_falls_back_to_fast_model(ctx: Context) -> None:
    reply = await MockProvider().complete_json(kind="hacks", tier="fast", system="", user="")
    provider = Scripted(RateLimited(None), RateLimited(None), reply)
    result = await run(ctx, provider)
    assert result.source == "ai"
    assert provider.calls[-1]["tier"] == "fast"


@pytest.mark.anyio
async def test_invalid_output_is_retried_once_with_the_error_appended(ctx: Context) -> None:
    good = await MockProvider().complete_json(kind="hacks", tier="main", system="", user="")
    provider = Scripted("not json", good)
    result = await run(ctx, provider)
    assert result.source == "ai"
    assert "previous reply was invalid" in provider.calls[1]["user"]


@pytest.mark.anyio
async def test_invalid_output_everywhere_falls_back_to_rules(ctx: Context) -> None:
    provider = Scripted(json.dumps({"hacks": [{"title": "x", "tier": "bogus"}]}))
    result = await run(ctx, provider)
    assert result.source == "rules" and not result.busy


@pytest.mark.anyio
async def test_provider_error_falls_back_and_is_busy(ctx: Context) -> None:
    result = await run(ctx, Scripted(ProviderError("boom")))
    assert result.source == "rules" and result.busy


@pytest.mark.anyio
async def test_results_are_cached(ctx: Context) -> None:
    provider = MockProvider()
    cache = MemoryCache()
    impacts = compute_impacts(ctx)
    first = await ai.generate("hacks", ctx, impacts, t, "en", provider, cache)

    class Boom:
        name = "boom"

        async def complete_json(self, **_: object) -> str:
            raise AssertionError("cache should have been used")

    second = await ai.generate("hacks", ctx, impacts, t, "en", Boom(), cache)
    assert second.output == first.output and second.source == "ai"


@pytest.mark.anyio
async def test_corrupt_cache_entry_is_ignored(ctx: Context) -> None:
    cache = MemoryCache()
    impacts = compute_impacts(ctx)
    await cache.set(ai.cache_key("hacks", ctx, impacts, "en"), "{broken", 60)
    result = await ai.generate("hacks", ctx, impacts, t, "en", MockProvider(), cache)
    assert result.source == "ai"


def test_provider_for_depends_on_settings() -> None:
    assert (
        ai.provider_for(
            Settings(mock_ai=True, groq_api_key="k", groq_model_main="a", groq_model_fast="b")
        )
        is None
    )
    assert ai.provider_for(Settings(mock_ai=False)) is None
    live = ai.provider_for(
        Settings(mock_ai=False, groq_api_key="k", groq_model_main="a", groq_model_fast="b")
    )
    assert live is not None and live.name == "groq"


def test_throttle_limits_per_client_and_recovers() -> None:
    now = [0.0]
    th = Throttle(limit=2, window_s=10, clock=lambda: now[0])
    assert th.allow("a") and th.allow("a") and not th.allow("a")
    assert th.allow("b")  # other clients are unaffected
    now[0] = 11
    assert th.allow("a")


# ------------------------------------------------------------------ Groq adapter --


def _groq(monkeypatch: pytest.MonkeyPatch, create: Any):  # type: ignore[no-untyped-def]
    from types import SimpleNamespace

    from clearair.ai.providers import GroqProvider

    provider = GroqProvider(
        Settings(mock_ai=False, groq_api_key="k", groq_model_main="big", groq_model_fast="small")
    )
    fake = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(provider, "_client", fake)
    return provider


@pytest.mark.anyio
async def test_groq_adapter_sends_json_mode_with_configured_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    seen: dict[str, Any] = {}

    async def create(**kwargs: Any) -> Any:
        seen.update(kwargs)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="{}"))])

    provider = _groq(monkeypatch, create)
    assert await provider.complete_json(kind="plan", tier="fast", system="s", user="u") == "{}"
    assert seen["model"] == "small" and seen["response_format"] == {"type": "json_object"}


@pytest.mark.anyio
async def test_groq_adapter_maps_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    import groq
    import httpx

    request = httpx.Request("POST", "https://api.groq.com/x")

    async def limited(**_: Any) -> Any:
        resp = httpx.Response(429, headers={"retry-after": "3"}, request=request)
        raise groq.RateLimitError("slow down", response=resp, body=None)

    async def broken(**_: Any) -> Any:
        raise groq.APIConnectionError(request=request)

    with pytest.raises(RateLimited) as limit:
        await _groq(monkeypatch, limited).complete_json(
            kind="plan", tier="main", system="", user=""
        )
    assert limit.value.retry_after == 3
    with pytest.raises(ProviderError):
        await _groq(monkeypatch, broken).complete_json(kind="plan", tier="main", system="", user="")


def test_groq_adapter_requires_configuration() -> None:
    from clearair.ai.providers import GroqProvider

    with pytest.raises(ProviderError):
        GroqProvider(Settings(mock_ai=True))
