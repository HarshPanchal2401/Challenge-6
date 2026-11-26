"""Ask ClearAir chatbot: live facts, conversation handling, streaming and fallbacks."""

import json
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

import pytest

from clearair.ai import chat
from clearair.ai.provider import Message, ProviderError, RateLimited, Tier
from clearair.ai.providers import MockProvider
from clearair.air.summary import summarize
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
