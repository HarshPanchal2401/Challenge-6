"""AI-backed HTML fragments (plan, indoor hacks, alternatives, chat)
and the impact tracker.

The household profile lives only in the browser. The page script POSTs it here, we validate it,
compute the impact numbers in code, ask the LLM to explain them (or use the rule-based planner)
and return a server-rendered, auto-escaped fragment. The AI is never called from the browser.
"""

import logging
from datetime import date, datetime, timedelta
from typing import Annotated, Literal, cast

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, StreamingResponse
from pydantic import BaseModel, Field, model_validator

from clearair import location as loc
from clearair.ai import chat as chat_ai
from clearair.ai import service as ai
from clearair.ai.fallback import action_for
from clearair.ai.provider import Kind, LLMProvider
from clearair.ai.throttle import Throttle, client_id
from clearair.air import service
from clearair.air.openmeteo import UpstreamError
from clearair.air.summary import InsufficientDataError
from clearair.cache import Cache
from clearair.deps import get_cache, get_http, get_now, get_provider, get_throttle
from clearair.i18n import resolve_locale, translator
from clearair.i18n.formatting import Formatter
from clearair.impact import tracker
from clearair.impact.scenarios import Context, compute_impacts, context_for
from clearair.profile import Profile
from clearair.ui import home_steps, whatif
from clearair.ui.templating import templates

log = logging.getLogger(__name__)
router = APIRouter(prefix="/fragments", default_response_class=HTMLResponse)

TEMPLATE: dict[str, str] = {
    "today": "fragments/today.html",
    "plan": "fragments/plan.html",
    "hacks": "fragments/hacks.html",
    "alternatives": "fragments/alternatives.html",
}


class FragmentRequest(BaseModel):
    profile: Profile = Field(default_factory=Profile)
    day: Literal["today", "tomorrow"] = "today"


class ChatRequest(BaseModel):
    profile: Profile = Field(default_factory=Profile)
    messages: list[chat_ai.Turn] = Field(min_length=1, max_length=40)

    @model_validator(mode="after")
    def _ends_with_question(self) -> "ChatRequest":
        last = self.messages[-1]
        if last.role != "user" or not 2 <= len(last.content.strip()) <= chat_ai.MAX_QUESTION:
            raise ValueError("the last message must be a user question of 2-300 characters")
        return self


IsoDate = Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")]
ActionId = Annotated[str, Field(min_length=1, max_length=80)]


class ImpactRequest(BaseModel):
    profile: Profile = Field(default_factory=Profile)
    # The browser's log: {action id: [local dates it was done]}, plus display names for actions
    # that are not impact-engine ids (e.g. a plan step). Validated and capped here.
    log: dict[ActionId, Annotated[list[IsoDate], Field(max_length=tracker.MAX_LOGS)]] = Field(
        default_factory=dict, max_length=80
    )
    labels: dict[ActionId, Annotated[str, Field(max_length=120)]] = Field(
        default_factory=dict, max_length=80
    )
    today: IsoDate | None = None


def _dates(values: list[str]) -> list[date]:
    out = []
    for v in values:
        try:
            out.append(date.fromisoformat(v))
        except ValueError:
            continue
    return out


def _message(request: Request, key: str, status: int) -> HTMLResponse:
    return templates.TemplateResponse(
        request, "fragments/message.html", {"key": key}, status_code=status
    )


class _Error(Exception):
    def __init__(self, response: HTMLResponse, key: str) -> None:
        self.response = response
        self.key = key


async def _context(
    request: Request,
    profile: Profile,
    http: httpx.AsyncClient,
    cache: Cache,
    now: datetime,
    day: str = "today",
) -> Context:
    """Same-origin check, saved location, forecast -> impact context. Raises `_Error`."""
    if not loc.is_same_origin(request):
        raise HTTPException(403)
    place = loc.from_cookie(request)
    if place is None:
        raise _Error(_message(request, "ai.need_location", 400), "ai.need_location")
    try:
        forecast, summary = await service.get_air(http, cache, place.lat, place.lon, now)
    except (UpstreamError, InsufficientDataError) as exc:
        raise _Error(
            _message(request, "errors.air_unavailable", 503), "errors.air_unavailable"
        ) from exc
    code = place.cc.upper() if place.cc else None
    ctx = context_for(profile, forecast, summary, code)
    if day == "tomorrow":
        ctx = context_for(profile, forecast, summary, code, ctx.day + timedelta(days=1))
    return ctx


Http = Annotated[httpx.AsyncClient, Depends(get_http)]
CacheDep = Annotated[Cache, Depends(get_cache)]
Now = Annotated[datetime, Depends(get_now)]
Provider = Annotated[LLMProvider | None, Depends(get_provider)]
ThrottleDep = Annotated[Throttle, Depends(get_throttle)]


@router.post("/chat", name="fragment_chat", response_model=None)
async def chat(
    body: ChatRequest,
    request: Request,
    http: Http,
    cache: CacheDep,
    now: Now,
    provider: Provider,
    throttle: ThrottleDep,
) -> StreamingResponse | PlainTextResponse:
    """Stream the chatbot's plain-text reply (the browser renders it with textContent)."""
    locale = resolve_locale(request)
    t = translator(locale.code)
    if not throttle.allow(client_id(request)):
        return PlainTextResponse(t("ai.throttled"), status_code=429)
    try:
        ctx = await _context(request, body.profile, http, cache, now)
    except _Error as err:
        return PlainTextResponse(t(err.key), status_code=err.response.status_code)
    place = loc.from_cookie(request)
    label = place.label if place else ""
    fmt = Formatter(locale.lang, t)
    stream = chat_ai.stream_reply(body.messages, ctx, label, t, fmt, provider, now)
    return StreamingResponse(
        stream,
        media_type="text/plain; charset=utf-8",
        headers={
            "Cache-Control": "no-store",
            "X-Accel-Buffering": "no",
            "X-ClearAir-Mode": "ai" if provider else "basic",
        },
    )


@router.post("/impact", name="fragment_impact")
async def impact(
    body: ImpactRequest, request: Request, http: Http, cache: CacheDep, now: Now
) -> HTMLResponse:
    """Actions the household can log, and the running totals. No AI involved."""
    try:
        ctx = await _context(request, body.profile, http, cache, now)
    except _Error as err:
        return err.response
    locale = resolve_locale(request)
    t = translator(locale.code)
    fmt = Formatter(locale.lang, t)
    impacts = compute_impacts(ctx)
    by_id = {e.id: e for e in impacts}
    log = {k: _dates(v) for k, v in body.log.items()}
    today = date.fromisoformat(body.today) if body.today else ctx.day
    week = tracker.week(log, today)
    counts = {k: len(set(v)) for k, v in log.items()}

    def describe(action_id: str) -> tuple[str, bool] | None:
        """(title, greener?) for a logged id, or None if we can't name it."""
        est = by_id.get(action_id)
        if est is not None:
            action = action_for(est, t)
            green = bool(est.co2e_avoided_kg or est.pm25_avoided_g)
            return (action.title, green) if action else None
        label = body.labels.get(action_id)
        return (label, action_id.startswith("swap:")) if label else None

    span = {d for d, _ in week.days}
    entries = []
    for action_id, dates in log.items():
        named = describe(action_id)
        if named:
            entries += [(d, named[0], named[1]) for d in set(dates) if d in span]
    entries.sort(key=lambda e: e[0], reverse=True)
    rows = [
        {
            "est": est,
            "action": action,
            "count": min(counts.get(est.id, 0), tracker.MAX_LOGS),
            "done_today": today in log.get(est.id, []),
        }
        for est in impacts
        if (action := action_for(est, t)) is not None
    ]
    peak = max((n for _, n in week.days), default=0) or 1
    # Health meter: how much less smog you breathe today, combining today's actions.
    left = 1.0
    for action_id, dates in log.items():
        est = by_id.get(action_id)
        if est and est.exposure_reduction_pct and today in dates:
            mid = (est.exposure_reduction_pct.low + est.exposure_reduction_pct.high) / 200
            left *= 1 - max(0.0, min(mid, 0.95))
    health_pct = round((1 - left) * 100)
    days_logged = {d for dates in log.values() for d in dates}
    per_day: dict[date, int] = {}
    for dates in log.values():
        for d in set(dates):
            per_day[d] = per_day.get(d, 0) + 1
    awards = [
        ("first", "check", bool(days_logged)),
        ("streak3", "flame", week.streak >= 3),
        ("streak7", "sparkles", week.streak >= 7),
        ("full_day", "sun", max(per_day.values(), default=0) >= 3),
        (
            "sleeper",
            "house",
            counts.get(next((i for i in by_id if i.startswith("purifier")), ""), 0) >= 3,
        ),
        ("commuter", "route", sum(n for i, n in counts.items() if i.startswith("commute_")) >= 3),
    ]
    return templates.TemplateResponse(
        request,
        "fragments/impact.html",
        {
            "rows": rows,
            "totals": tracker.totals(impacts, counts),
            "week_totals": tracker.totals(impacts, week.counts),
            "week": week,
            "peak": peak,
            "entries": entries[:12],
            "air_count": sum(1 for e in entries if not e[2]),
            "green_count": sum(1 for e in entries if e[2]),
            "health_pct": health_pct,
            "awards": awards,
            "fmt": fmt,
        },
    )


@router.post("/{kind}", name="fragment")
async def fragment(
    kind: str,
    body: FragmentRequest,
    request: Request,
    http: Http,
    cache: CacheDep,
    now: Now,
    provider: Provider,
    throttle: ThrottleDep,
) -> HTMLResponse:
    if kind not in TEMPLATE:
        raise HTTPException(404)
    if not throttle.allow(client_id(request)):
        return _message(request, "ai.throttled", 429)
    try:
        ctx = await _context(request, body.profile, http, cache, now, body.day)
    except _Error as err:
        return err.response
    impacts = compute_impacts(ctx)
    locale = resolve_locale(request)
    t = translator(locale.code)
    ai_kind: Kind = "plan" if kind == "today" else cast(Kind, kind)  # Today: the plan's top 3
    result = await ai.generate(ai_kind, ctx, impacts, t, locale.code, provider, cache)
    return templates.TemplateResponse(
        request,
        TEMPLATE[kind],
        {
            "whatif": whatif.build(ctx) if kind == "alternatives" else None,
            "home": home_steps.build(pm, ctx.profile)
            if kind == "hacks" and (pm := ctx.summary.current.pm2_5) is not None
            else None,
            "result": result,
            "out": result.output,
            "impacts": {e.id: e for e in impacts},
            "fmt": Formatter(locale.lang, t),
            "day": body.day,
            "now_local": now.astimezone(ctx.tz).strftime("%H:%M") if body.day == "today" else None,
        },
    )
