"""Generate plans, hacks and alternatives: cache -> LLM -> validate -> rule-based fallback.

Facts stay in code: the prompt contains only pre-computed numbers, and the model may only
*reference* impact estimates by id. Chain on failure:
429 -> retry once -> other model -> rule-based output (flagged `busy`);
invalid JSON/schema -> retry once with the error appended -> rule-based output.
"""

import asyncio
import hashlib
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from pydantic import ValidationError

from clearair.ai import fallback
from clearair.ai.provider import Kind, LLMProvider, ProviderError, RateLimited, Tier
from clearair.ai.providers import GeminiProvider, GroqProvider
from clearair.ai.schemas import (
    Alternatives,
    ChatReply,
    DailyPlan,
    IndoorHacks,
    Output,
    drop_unknown_refs,
)
from clearair.air.summary import AirSummary
from clearair.cache import Cache
from clearair.config import Settings
from clearair.health.aqi_bands import band as health_band
from clearair.i18n import Translator
from clearair.impact.models import ImpactEstimate
from clearair.impact.scenarios import Context

log = logging.getLogger(__name__)

Source = Literal["ai", "rules"]
CACHE_TTL_S = 60 * 60
MAX_RETRY_WAIT_S = 2.0

SCHEMAS: dict[Kind, type[Output]] = {
    "plan": DailyPlan,
    "hacks": IndoorHacks,
    "alternatives": Alternatives,
    "chat": ChatReply,
}

SYSTEM = """You are ClearAir, a calm, practical assistant helping a family cope with air pollution.
Tone: reassuring, practical, non-judgmental. Never shame anyone for their situation or budget.
Rules:
- Use ONLY the facts in the user message. Never invent numbers, thresholds or health claims.
- Do not write any impact numbers (percentages, kg, grams, money). To attach an impact to an item,
  set "impactRef" to one of the provided impact ids; otherwise leave it out.
- You are not a doctor. Do not diagnose. For symptoms, point to a clinician; for severe symptoms,
  point to emergency care.
- Prefer free options first, then low-cost, then investments. Respect the household budget.
- Be culturally neutral. Use plain, short sentences. Write everyday words, never raw codes from
  the facts (say "petrol car", not "car_petrol"; "LPG stove", not "lpg").
- Reply with ONE JSON object only, matching the schema below, with camelCase keys."""

SCHEMA_HINT: dict[Kind, str] = {
    "plan": (
        '{"summary": str, "timeBlocks": [{"start": "HH:MM", "end": "HH:MM", "activity": str, '
        '"location": "indoor|outdoor|transit", "riskLevel": "low|moderate|high|very_high", '
        '"advice": str, "lowerEmissionOption": str?, "impactRef": str?}], '
        '"topThreeActions": [{"title": str, "detail": str, "impactRef": str?}] (max 3), '
        '"healthNotes": [str]}. Blocks must be in time order and not overlap.'
    ),
    "hacks": (
        '{"hacks": [{"title": str, "tier": "free|low_cost|investment", "steps": [str], '
        '"estimatedCost": str (short, e.g. "Free" or "About 1,500 rupees"), '
        '"impactRef": str?, "caution": str?}]}. Free tier first.'
    ),
    "chat": (
        '{"answer": str}. At most 90 words, plain sentences, no markdown. Answer only from the '
        "facts given. If the question is not about air quality, health protection or reducing "
        "emissions, politely say you can only help with those."
    ),
    "alternatives": (
        '{"swaps": [{"category": "heating|cooking|transport|energy|waste", "current": str, '
        '"alternative": str, "feasibilityNotes": str, "impactRef": str?, "firstStep": str}]}'
    ),
}


@dataclass(frozen=True)
class Result:
    output: Output
    source: Source
    busy: bool = False  # True when the AI was rate-limited or unavailable


def provider_for(settings: Settings) -> LLMProvider | None:
    """The configured AI provider; None means "use the rule-based planner" (MOCK_AI or no key)."""
    if not settings.ai_enabled:
        return None
    if settings.ai_provider == "gemini":
        return GeminiProvider(settings)
    return GroqProvider(settings)


def _guidance(level: int, t: Translator) -> dict[str, str | None]:
    b = health_band(level)
    return {
        "category": b.category,
        "everyone": t(b.everyone) if b.everyone else None,
        "sensitive": t(b.sensitive) if b.sensitive else None,
    }


def _facts(
    kind: Kind, ctx: Context, impacts: list[ImpactEstimate], t: Translator
) -> dict[str, object]:
    s: AirSummary = ctx.summary
    cur = s.current
    return {
        "task": kind,
        "date": ctx.day.isoformat(),
        "household": ctx.profile.ai_context(),
        "air": {
            "usAqi": cur.us.value,
            "category": cur.us.level,  # 0 good .. 5 hazardous
            "dominantPollutant": str(getattr(cur.dominant, "value", cur.dominant)),
            "pm25": round(cur.pm2_5, 1) if cur.pm2_5 is not None else None,
            "guidance": _guidance(cur.us.level, t),
            "bestOutdoorWindows": [
                {"start": w.start.isoformat(), "end": w.end.isoformat(), "meanPm25": w.mean_pm2_5}
                for w in s.windows
                if w.kind == "outdoor"
            ][:3],
        },
        "impacts": [
            {
                "id": e.id,
                "exposureReductionPct": e.exposure_reduction_pct.model_dump()
                if e.exposure_reduction_pct
                else None,
                "co2eAvoidedKg": e.co2e_avoided_kg.model_dump() if e.co2e_avoided_kg else None,
                "period": e.period,
            }
            for e in impacts
        ],
    }


def cache_key(kind: Kind, ctx: Context, impacts: list[ImpactEstimate], locale: str) -> str:
    facts = _facts_for_key(ctx, impacts)
    digest = hashlib.sha256(json.dumps(facts, sort_keys=True, default=str).encode()).hexdigest()
    return f"ai:v1:{kind}:{locale}:{digest[:24]}"


def _facts_for_key(ctx: Context, impacts: list[ImpactEstimate]) -> dict[str, object]:
    cur = ctx.summary.current
    return {
        "profile": ctx.profile.ai_context(),
        "day": ctx.day.isoformat(),
        "aqi_level": cur.us.level,
        "aqi_bucket": round(cur.us.value / 25),
        "impacts": sorted(e.id for e in impacts),
    }


def _parse(kind: Kind, raw: str, valid_ids: set[str]) -> Output:
    model = SCHEMAS[kind].model_validate_json(raw)
    return drop_unknown_refs(model, valid_ids)


def _rules(kind: Kind, ctx: Context, impacts: list[ImpactEstimate], t: Translator) -> Output:
    if kind == "plan":
        return fallback.fallback_plan(ctx.summary, ctx.profile, impacts, t, day=ctx.day)
    if kind == "hacks":
        return fallback.fallback_hacks(ctx.profile, impacts, t)
    return fallback.fallback_alternatives(ctx.profile, impacts, t)


async def _call(provider: LLMProvider, kind: Kind, tier: Tier, system: str, user: str) -> str:
    try:
        return await provider.complete_json(kind=kind, tier=tier, system=system, user=user)
    except RateLimited as exc:
        await asyncio.sleep(min(exc.retry_after or 1.0, MAX_RETRY_WAIT_S))
        return await provider.complete_json(kind=kind, tier=tier, system=system, user=user)


async def _ask_tier(
    provider: LLMProvider, kind: Kind, tier: Tier, system: str, user: str, valid_ids: set[str]
) -> Output:
    raw = await _call(provider, kind, tier, system, user)
    try:
        return _parse(kind, raw, valid_ids)
    except (ValidationError, ValueError) as exc:
        problem = str(exc)[:600]
        retry_user = (
            f"{user}\n\nYour previous reply was invalid: {problem}\nReturn valid JSON only."
        )
        raw = await _call(provider, kind, tier, system, retry_user)
        return _parse(kind, raw, valid_ids)


async def run_chain(
    kind: Kind,
    provider: LLMProvider | None,
    cache: Cache,
    key: str,
    user: str,
    valid_ids: set[str],
    rules: Callable[[], Output],
) -> Result:
    """cache -> LLM (main, then fast) -> rule-based output. See the module docstring."""
    if provider is None:
        return Result(rules(), "rules")
    cached = await cache.get(key)
    if cached:
        try:
            return Result(SCHEMAS[kind].model_validate_json(cached), "ai")
        except ValidationError:
            log.warning("Discarding invalid cached AI output %s", key)

    system = SYSTEM + "\n\nSchema: " + SCHEMA_HINT[kind]
    busy = False
    tiers: tuple[Tier, ...] = ("main", "fast")
    for tier in tiers:
        try:
            out = await _ask_tier(provider, kind, tier, system, user, valid_ids)
        except RateLimited:
            busy = True
            log.warning("Groq rate limit on %s tier", tier)
        except (ProviderError, ValueError) as exc:  # ValidationError is a ValueError
            busy = busy or isinstance(exc, ProviderError)
            log.warning("AI %s tier failed: %s", tier, type(exc).__name__)
        else:
            await cache.set(key, out.model_dump_json(by_alias=True), CACHE_TTL_S)
            return Result(out, "ai")
    return Result(rules(), "rules", busy=busy)


async def generate(
    kind: Kind,
    ctx: Context,
    impacts: list[ImpactEstimate],
    t: Translator,
    locale: str,
    provider: LLMProvider | None,
    cache: Cache,
) -> Result:
    user = json.dumps(_facts(kind, ctx, impacts, t), default=str)
    return await run_chain(
        kind,
        provider,
        cache,
        cache_key(kind, ctx, impacts, locale),
        user,
        {e.id for e in impacts},
        lambda: _rules(kind, ctx, impacts, t),
    )
