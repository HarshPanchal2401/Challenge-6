"""Ask ClearAir chatbot: live facts, conversation handling, streaming and fallbacks."""

import json
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

import pytest

from clearair.ai import chat
from clearair.ai.provider import Message, ProviderError, RateLimited, Tier
from clearair.ai.providers import MockProvider
from clearair.air.summary import WindowOut, summarize
from clearair.config import Settings
from clearair.i18n import translator
from clearair.i18n.formatting import Formatter
from clearair.impact.scenarios import Context, context_for
from clearair.profile import Profile
from tests.fakes import NOW
from tests.test_impact import FULL_PROFILE
from tests.test_summary import fixture_forecast

t = translator("en")
fmt = Formatter("en", t)


@pytest.fixture(scope="module")
def ctx() -> Context:
    forecast = fixture_forecast("delhi")
    summary = summarize(forecast, NOW, fetched_at=NOW)
    return context_for(Profile.model_validate(FULL_PROFILE), forecast, summary, "IN")


class Streamer:
    """Fake provider: per tier, a list of chunks or an exception (raised after `after` chunks)."""

    name = "fake"

    def __init__(self, plan: dict[Tier, tuple[list[str], Exception | None]]) -> None:
        self.plan = plan
        self.seen: list[tuple[Tier, list[Message]]] = []

    async def complete_json(self, **_: Any) -> str:  # pragma: no cover - not used by chat
        return "{}"

    async def stream_text(self, *, tier: Tier, messages: list[Message]) -> AsyncIterator[str]:
        self.seen.append((tier, messages))
        chunks, error = self.plan[tier]
        for c in chunks:
            yield c
        if error:
            raise error


def _turns(*texts: str) -> list[chat.Turn]:
    roles = ("user", "assistant")
    return [chat.Turn(role=roles[i % 2], content=x) for i, x in enumerate(texts)]


async def _collect(turns: list[chat.Turn], ctx: Context, provider: Any, now: datetime = NOW) -> str:
    return "".join(
        [c async for c in chat.stream_reply(turns, ctx, "Delhi, India", t, fmt, provider, now)]
    )


def test_live_facts_are_real_numbers_from_the_forecast(ctx: Context) -> None:
    facts = chat.live_facts(ctx, "Delhi, India", t)
    now = facts["now"]
    assert isinstance(now, dict)
    assert now["usAqi"] == ctx.summary.current.us.value
    assert now["pollutantsUgM3"]["pm2_5"] == round(ctx.summary.current.pm2_5 or 0, 1)
    assert facts["place"] == "Delhi, India"
    outlook = facts["outlookPm25"]
    assert isinstance(outlook, list) and len(outlook) >= 12
    assert facts["impactEstimates"] and facts["bestTimes"]
    # The household is counts and flags only, and everything is JSON-serialisable.
    assert facts["household"] == ctx.profile.ai_context()
    json.dumps(facts, default=str)


def test_messages_carry_live_data_and_trimmed_history(ctx: Context) -> None:
    turns = _turns(*[f"message {i}" for i in range(19)])
    msgs = chat.build_messages(turns, ctx, "Delhi", t)
    assert msgs[0]["role"] == "system" and "LIVE DATA" in msgs[0]["content"]
    assert str(ctx.summary.current.us.value) in msgs[0]["content"]
    assert len(msgs) == 1 + chat.MAX_TURNS and msgs[-1]["content"] == "message 18"


def test_chat_prompt_uses_forecast_ventilation_window(ctx: Context) -> None:
    window = WindowOut(
        kind="ventilate",
        start=NOW,
        end=NOW + timedelta(hours=1),
        mean_pm2_5=15.0,
        level=1,
    )
    summary = ctx.summary.model_copy(update={"windows": [window]})
    messages = chat.build_messages(
        _turns("Can I open a window?"), replace(ctx, summary=summary), "Delhi", t
    )
    ventilation = next(
        line
        for line in messages[0]["content"].splitlines()
        if line.startswith("Open-windows periods:")
    )
    assert "15:20" in ventilation and "16:20" in ventilation


@pytest.mark.anyio
async def test_streams_main_model_reply_with_conversation(ctx: Context) -> None:
    fake = Streamer({"main": (["Hello ", "there."], None), "fast": ([], None)})
    out = await _collect(_turns("Is it bad?", "Yes, very.", "What about tomorrow?"), ctx, fake)
    assert out == "Hello there."
    tier, msgs = fake.seen[0]
    assert tier == "main" and [m["role"] for m in msgs] == ["system", "user", "assistant", "user"]


@pytest.mark.anyio
async def test_falls_back_to_fast_model_then_rules(ctx: Context) -> None:
    fake = Streamer({"main": ([], RateLimited(1)), "fast": (["Fast answer"], None)})
    assert await _collect(_turns("Mask?"), ctx, fake) == "Fast answer"

    down = Streamer({"main": ([], ProviderError("x")), "fast": ([], RateLimited())})
    out = await _collect(_turns("Do I need a mask?"), ctx, down)
    assert out.startswith("Right now the air is") and t("ai.busy") in out


@pytest.mark.anyio
async def test_mid_stream_failure_says_answer_was_cut(ctx: Context) -> None:
    fake = Streamer({"main": (["Partial"], ProviderError("x")), "fast": (["never"], None)})
    out = await _collect(_turns("Mask?"), ctx, fake)
    assert out.startswith("Partial") and t("chat.cut_off") in out and "never" not in out


@pytest.mark.anyio
async def test_empty_ai_reply_tries_next_model(ctx: Context) -> None:
    fake = Streamer({"main": ([], None), "fast": (["ok"], None)})
    assert await _collect(_turns("Mask?"), ctx, fake) == "ok"


@pytest.mark.anyio
async def test_basic_mode_answer_uses_live_trend(ctx: Context) -> None:
    out = await _collect(_turns("hello"), ctx, None)
    assert out.startswith("Right now the air is") and "µg/m³" in out


@pytest.mark.anyio
async def test_mock_provider_streams() -> None:
    words = [w async for w in MockProvider().stream_text(tier="main", messages=[])]
    assert "".join(words).startswith("[mock]")


@pytest.mark.anyio
async def test_groq_stream_adapter(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    import groq
    import httpx

    from clearair.ai.providers import GroqProvider

    seen: dict[str, Any] = {}

    def chunk(text: str | None) -> Any:
        return SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=text))])

    async def stream() -> AsyncIterator[Any]:
        for c in (chunk("Hi"), chunk(None), SimpleNamespace(choices=[]), chunk(" all")):
            yield c

    async def create(**kwargs: Any) -> Any:
        seen.update(kwargs)
        return stream()

    provider = GroqProvider(
        Settings(
            mock_ai=False,
            groq_api_key="k",
            groq_model_main="big",
            groq_model_fast="small",
            groq_reasoning_effort="low",
        )
    )
    fake = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(provider, "_client", fake)
    msgs: list[Message] = [{"role": "user", "content": "q"}]
    out = [c async for c in provider.stream_text(tier="main", messages=msgs)]
    assert out == ["Hi", " all"]
    assert seen["stream"] is True and seen["model"] == "big" and seen["reasoning_effort"] == "low"

    async def limited(**_: Any) -> Any:
        req = httpx.Request("POST", "https://api.groq.com/x")
        raise groq.RateLimitError("slow", response=httpx.Response(429, request=req), body=None)

    monkeypatch.setattr(
        provider,
        "_client",
        SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=limited))),
    )
    with pytest.raises(RateLimited):
        [c async for c in provider.stream_text(tier="main", messages=msgs)]


def test_empty_env_values_mean_not_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "")
    monkeypatch.setenv("MOCK_AI", "false")
    assert Settings(_env_file=None).groq_api_key is None
    assert not Settings(_env_file=None).ai_enabled


# ------------------------------------------------------------------ Gemini adapter --


def _gemini(handler: Any) -> Any:
    import httpx

    from clearair.ai.providers import GeminiProvider
    from clearair.ai.providers.gemini import BASE_URL

    settings = Settings(
        _env_file=None,
        ai_provider="gemini",
        mock_ai=False,
        gemini_api_key="g",
        gemini_model_main="gemini-main",
        gemini_reasoning_effort="low",
    )
    client = httpx.AsyncClient(base_url=BASE_URL, transport=httpx.MockTransport(handler))
    return GeminiProvider(settings, client)


@pytest.mark.anyio
async def test_gemini_json_and_stream() -> None:
    import httpx

    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        bodies.append(body)
        if body.get("stream"):
            sse = (
                'data: {"choices":[{"delta":{"content":"Hello"}}]}\n\n'
                'data: {"choices":[{"delta":{}}]}\n\n'
                ": keep-alive\n\n"
                "data: not json\n\n"
                'data: {"choices":[{"delta":{"content":" world"}}]}\n\n'
                "data: [DONE]\n\n"
            )
            return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"a":1}'}}]})

    provider = _gemini(handler)
    assert await provider.complete_json(kind="plan", tier="main", system="s", user="u") == '{"a":1}'
    msgs: list[Message] = [{"role": "user", "content": "q"}]
    assert [c async for c in provider.stream_text(tier="fast", messages=msgs)] == [
        "Hello",
        " world",
    ]
    assert bodies[0]["response_format"] == {"type": "json_object"}
    assert bodies[0]["reasoning_effort"] == "low"
    assert bodies[1]["model"] == "gemini-main"  # no fast model set: uses main


@pytest.mark.anyio
async def test_gemini_maps_errors() -> None:
    import httpx

    def limited(_: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"retry-after": "4"})

    def broken(_: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "x"})

    def weird(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"nope": True})

    def offline(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    msgs: list[Message] = [{"role": "user", "content": "q"}]
    with pytest.raises(RateLimited) as info:
        await _gemini(limited).complete_json(kind="plan", tier="main", system="s", user="u")
    assert info.value.retry_after == 4
    with pytest.raises(RateLimited):
        [c async for c in _gemini(limited).stream_text(tier="main", messages=msgs)]
    for handler in (broken, weird, offline):
        with pytest.raises(ProviderError):
            await _gemini(handler).complete_json(kind="plan", tier="main", system="s", user="u")
    with pytest.raises(ProviderError):
        [c async for c in _gemini(offline).stream_text(tier="main", messages=msgs)]


def test_provider_selection() -> None:
    from clearair.ai.providers import GeminiProvider, GroqProvider
    from clearair.ai.service import provider_for

    base: dict[str, Any] = {"_env_file": None, "mock_ai": False}
    gemini = Settings(**base, ai_provider="gemini", gemini_api_key="g", gemini_model_main="m")
    assert isinstance(provider_for(gemini), GeminiProvider)
    groq = Settings(
        **base, ai_provider="groq", groq_api_key="k", groq_model_main="a", groq_model_fast="b"
    )
    assert isinstance(provider_for(groq), GroqProvider)
    assert provider_for(Settings(**base, ai_provider="gemini")) is None  # no key: basic mode
    with pytest.raises(ProviderError):
        GeminiProvider(Settings(**base))
