"""Ask ClearAir: a multi-turn chatbot grounded in live air data for the user's city.

Every request rebuilds a LIVE DATA block from the current forecast: current pollutants, the
next 48 hours, best windows, health guidance for this AQI band, and the household's
code-computed impact estimates. The model answers conversationally from those facts only,
streamed as plain text. The household is sent as counts and flags, never names.
Without an AI key, keyword rules answer from the same live data (basic mode).
"""

import json
import logging
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from clearair.ai.fallback import action_for
from clearair.ai.provider import LLMProvider, Message, ProviderError, Tier
from clearair.ai.service import _guidance
from clearair.air.aqi_convert import CATEGORIES, Scale
from clearair.health import quick_answers as qa
from clearair.i18n import Translator
from clearair.i18n.formatting import Formatter
from clearair.impact.scenarios import Context, compute_impacts

log = logging.getLogger(__name__)

MAX_QUESTION = 300
MAX_TURNS = 12  # conversation turns sent to the model (older ones are dropped)
MAX_TURN_CHARS = 2000

# Starter questions shown to everyone (message keys under chat.starters.*).
STARTERS = ("kids", "mask", "windows", "outdoors")

INTENTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("kids", ("kid", "child", "baby", "school", "play")),
    ("mask", ("mask", "n95", "kn95", "ffp2", "respirator")),
    ("windows", ("window", "air out", "ventilat", "fresh air", "open the")),
    ("purifier", ("purifier", "hepa", "filter")),
    (
        "outdoors",
        ("walk", "run", "jog", "exercise", "outside", "outdoor", "go out", "cycle", "bike", "time"),
    ),
)

SYSTEM = """You are ClearAir, a warm, knowledgeable assistant that helps families protect their \
health from air pollution (especially winter smog) and cut their own emissions.
How to answer:
- Talk naturally, like an expert friend. Answer the actual question first, then give specific, \
practical advice using times and numbers from LIVE DATA (say "around 3 PM", not ISO dates).
- Use ONLY the numbers in LIVE DATA. Never invent readings, forecasts, thresholds or impact \
numbers. If something is not in LIVE DATA, say you do not have that data.
- Tailor advice to the household (children, older adults, pregnancy, asthma/COPD, heart \
conditions, heating, commute, purifier) when relevant. Respect their budget; free options first.
- Usually 60-160 words. Plain text only: short paragraphs, and "- " bullets when listing steps. \
No markdown headings, bold, links or tables.
- You are not a doctor: never diagnose. For worrying symptoms suggest a clinician; for chest \
pain, severe breathlessness, blue lips or confusion, tell them to call emergency services now.
- Stay on topic (air quality, health protection, indoor air, smog and weather, reducing \
emissions, using ClearAir). For anything else, kindly say what you can help with.
- Reply in the language the user writes in.
About ClearAir (for questions about the app itself):
- The household profile stays on the user's device. The AI only receives counts and yes/no \
health flags, never names. The user can clear everything in "My family & settings".
- Air data comes from the Open-Meteo forecast (CAMS), shown as US AQI, India's national AQI and \
the European AQI. People usually pick the index their local news uses.
- Impact numbers (smog breathed, CO2 avoided) are estimates with ranges, calculated by ClearAir's \
own formulas from the household's details; the AI never makes numbers up.
- Sections: Today, Home air, Greener choices, My impact, Community, My family & settings."""


class Turn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=MAX_TURN_CHARS)


def intent_of(question: str) -> str | None:
    q = question.lower()
    return next((name for name, words in INTENTS if any(w in q for w in words)), None)


def _local(dt: datetime, ctx: Context) -> str:
    return dt.astimezone(ctx.tz).strftime("%a %H:%M")


def _category(level: int | None, t: Translator) -> str | None:
    return None if level is None else t("aqi.us." + CATEGORIES[Scale.US][level])


def _impacts(ctx: Context, t: Translator) -> list[dict[str, object]]:
    out: list[dict[str, object]] = []
    for e in compute_impacts(ctx):
        action = action_for(e, t)
        out.append(
            {
                "action": action.title if action else e.id,
                "personalExposureChangePct": e.exposure_reduction_pct.model_dump()
                if e.exposure_reduction_pct
                else None,
                "co2eAvoidedKg": e.co2e_avoided_kg.model_dump() if e.co2e_avoided_kg else None,
                "pm25EmissionsAvoidedG": e.pm25_avoided_g.model_dump()
                if e.pm25_avoided_g
                else None,
                "per": e.period,
                "confidence": e.confidence,
            }
        )
    return out


def live_facts(ctx: Context, place: str, t: Translator) -> dict[str, object]:
    """Everything the chatbot may state, computed in code from the live forecast."""
    s = ctx.summary
    cur = s.current
    hour = next((h for h in ctx.forecast.hours if h.time == cur.time), None)
    readings = {
        "pm2_5": hour.pm2_5 if hour else None,
        "pm10": hour.pm10 if hour else None,
        "no2": hour.no2 if hour else None,
        "o3": hour.o3 if hour else None,
        "so2": hour.so2 if hour else None,
        "co": hour.co if hour else None,
    }
    outlook = [
        {
            "time": _local(p.time, ctx),
            "pm25": round(p.pm2_5) if p.pm2_5 is not None else None,
            "category": _category(p.level, t),
            "windMs": round(p.wind_speed_ms, 1) if p.wind_speed_ms is not None else None,
        }
        for i, p in enumerate(s.chart)
        if (i < 24 and i % 2 == 0) or i % 4 == 0
    ]
    return {
        "place": place,
        "localTimeNow": _local(cur.time, ctx),
        "now": {
            "usAqi": cur.us.value,
            "category": _category(cur.us.level, t),
            "indiaNaqi": cur.naqi.value if cur.naqi else None,
            "europeanAqi": cur.eu.value if cur.eu else None,
            "mainPollutant": str(getattr(cur.dominant, "value", cur.dominant)),
            "pollutantsUgM3": {k: round(v, 1) for k, v in readings.items() if v is not None},
            "temperatureC": cur.temperature_c,
            "windMs": cur.wind_speed_ms,
            "boundaryLayerM": hour.boundary_layer_m if hour else None,
        },
        "healthGuidanceForThisLevel": _guidance(cur.us.level, t),
        "outlookPm25": outlook,
        "bestTimes": [
            {
                "for": "outdoor activity" if w.kind == "outdoor" else "opening windows",
                "from": _local(w.start, ctx),
                "to": _local(w.end, ctx),
                "meanPm25": w.mean_pm2_5,
            }
            for w in s.windows
        ][:6],
        "household": ctx.profile.ai_context(),
        "impactEstimates": _impacts(ctx, t),
        "dataSource": "Open-Meteo air quality forecast (CAMS), updated hourly",
    }


def _rule_answer(question: str, ctx: Context, t: Translator, fmt: Formatter, now: datetime) -> str:
    s = ctx.summary
    level = s.current.us.level
    category = t("aqi.us." + CATEGORIES[Scale.US][level])
    tz = ctx.forecast.timezone
    now_line = t("chat.now", category=category, aqi=s.current.us.value)
    intent = intent_of(question)

    if intent == "kids":
        return f"{now_line} {t(qa.kids_outdoor_play(level).reason)}"
    if intent == "mask":
        ans = qa.mask_needed(level, ctx.profile.has_sensitive_member)
        return f"{now_line} {t(ans.reason)}"
    if intent == "windows":
        ans = qa.safe_to_ventilate(s, now)
        params = {k: v for k, v in ans.params.items() if k not in ("start", "end")}
        start, end = ans.params.get("start"), ans.params.get("end")
        if isinstance(start, datetime) and isinstance(end, datetime):
            params["day"] = fmt.day(start, tz, ctx.day)
            params["range"] = fmt.hour_range(start, end, tz)
        return f"{now_line} {t(ans.reason, **params)}"
    if intent == "purifier":
        return f"{now_line} {t('chat.purifier')}"
    if intent == "outdoors":
        windows = [w for w in s.windows if w.kind == "outdoor" and w.end > now]
        if windows:
            w = windows[0]
            best = t(
                "chat.outdoor_best",
                day=fmt.day(w.start, tz, ctx.day),
                range=fmt.hour_range(w.start, w.end, tz),
            )
        else:
            best = t("chat.outdoor_none")
        mask = (
            f" {t(qa.mask_needed(level, ctx.profile.has_sensitive_member).reason)}"
            if level >= 3
            else ""
        )
        return f"{now_line} {best}{mask}"
    return f"{now_line} {t('chat.default')}"


def _trend(ctx: Context, t: Translator, fmt: Formatter) -> str:
    """One data-driven sentence about the next 12 hours (basic mode)."""
    pts = [p for p in ctx.summary.chart[1:13] if p.pm2_5 is not None]
    now_pm = ctx.summary.current.pm2_5
    if not pts or now_pm is None or now_pm <= 0:
        return ""
    low = min(pts, key=lambda p: p.pm2_5 or 0.0)
    high = max(pts, key=lambda p: p.pm2_5 or 0.0)
    tz = ctx.forecast.timezone
    if high.pm2_5 is not None and high.pm2_5 > now_pm * 1.25:
        return " " + t("chat.trend_worse", pm=round(high.pm2_5), at=fmt.time(high.time, tz))
    if low.pm2_5 is not None and low.pm2_5 < now_pm * 0.75:
        return " " + t("chat.trend_better", pm=round(low.pm2_5), at=fmt.time(low.time, tz))
    return " " + t("chat.trend_steady", pm=round(now_pm))


def rule_reply(question: str, ctx: Context, t: Translator, fmt: Formatter, now: datetime) -> str:
    return _rule_answer(question, ctx, t, fmt, now) + _trend(ctx, t, fmt)


def build_messages(turns: list[Turn], ctx: Context, place: str, t: Translator) -> list[Message]:
    facts = json.dumps(live_facts(ctx, place, t), default=str, ensure_ascii=False)
    history: list[Message] = [{"role": x.role, "content": x.content} for x in turns[-MAX_TURNS:]]
    return [{"role": "system", "content": f"{SYSTEM}\n\nLIVE DATA:\n{facts}"}, *history]


async def stream_reply(
    turns: list[Turn],
    ctx: Context,
    place: str,
    t: Translator,
    fmt: Formatter,
    provider: LLMProvider | None,
    now: datetime,
) -> AsyncIterator[str]:
    """Yield the assistant's reply as text chunks: main model -> fast model -> rules."""
    question = turns[-1].content[:MAX_QUESTION]
    if provider is None:
        yield rule_reply(question, ctx, t, fmt, now)
        return
    messages = build_messages(turns, ctx, place, t)
    tiers: tuple[Tier, ...] = ("main", "fast")
    for tier in tiers:
        started = False
        try:
            async for chunk in provider.stream_text(tier=tier, messages=messages):
                started = True
                yield chunk
        except ProviderError as exc:  # includes RateLimited
            log.warning("Chat %s tier failed: %s", tier, type(exc).__name__)
            if started:  # cut off mid-answer: say so rather than start over
                yield "\n\n" + t("chat.cut_off")
                return
            continue
        if started:
            return
    yield rule_reply(question, ctx, t, fmt, now) + "\n\n" + t("ai.busy")
