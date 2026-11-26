"""Ask ClearAir: short answers grounded in today's air and the household profile.

The LLM only sees the same pre-computed facts as the plan (never raw profile details beyond
counts and flags) plus the question. Without AI, keyword rules answer the common questions
from the verified health bands and forecast windows. Either way the answer is plain text.
"""

import hashlib
import json
from datetime import datetime

from clearair.ai.provider import LLMProvider
from clearair.ai.schemas import ChatReply, Output
from clearair.ai.service import Result, _facts, run_chain
from clearair.air.aqi_convert import CATEGORIES, Scale
from clearair.cache import Cache
from clearair.health import quick_answers as qa
from clearair.i18n import Translator
from clearair.i18n.formatting import Formatter
from clearair.impact.scenarios import Context

MAX_QUESTION = 300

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


def intent_of(question: str) -> str | None:
    q = question.lower()
    return next((name for name, words in INTENTS if any(w in q for w in words)), None)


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


async def answer(
    question: str,
    ctx: Context,
    t: Translator,
    fmt: Formatter,
    locale: str,
    provider: LLMProvider | None,
    cache: Cache,
    now: datetime,
) -> Result:
    question = " ".join(question.split())[:MAX_QUESTION]
    facts = _facts("chat", ctx, [], t)
    facts["question"] = question
    digest = hashlib.sha256(
        json.dumps(
            [facts["household"], facts["air"], question, ctx.day.isoformat()], default=str
        ).encode()
    ).hexdigest()

    def rules() -> Output:
        return ChatReply(answer=_rule_answer(question, ctx, t, fmt, now))

    return await run_chain(
        "chat",
        provider,
        cache,
        f"ai:v1:chat:{locale}:{digest[:24]}",
        json.dumps(facts, default=str),
        set(),
        rules,
    )
