"""AI-backed HTML fragments (plan, indoor hacks, alternatives, chat)
and the impact tracker.

The household profile lives only in the browser. The page script POSTs it here, we validate it,
compute the impact numbers in code, ask the LLM to explain them (or use the rule-based planner)
and return a server-rendered, auto-escaped fragment. The AI is never called from the browser.
"""

import logging
from datetime import datetime, timedelta
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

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
from clearair.ui.templating import templates

log = logging.getLogger(__name__)
router = APIRouter(prefix="/fragments", default_response_class=HTMLResponse)

TEMPLATE: dict[Kind, str] = {
    "plan": "fragments/plan.html",
    "hacks": "fragments/hacks.html",
    "alternatives": "fragments/alternatives.html",
}


class FragmentRequest(BaseModel):
    profile: Profile = Field(default_factory=Profile)
    day: Literal["today", "tomorrow"] = "today"


class ChatRequest(BaseModel):
    profile: Profile = Field(default_factory=Profile)
    question: str = Field(min_length=2, max_length=chat_ai.MAX_QUESTION)


class ImpactRequest(BaseModel):
    profile: Profile = Field(default_factory=Profile)
    counts: dict[str, int] = Field(default_factory=dict, max_length=60)
    today: list[str] = Field(default_factory=list, max_length=60)


def _message(request: Request, key: str, status: int) -> HTMLResponse:
    return templates.TemplateResponse(
        request, "fragments/message.html", {"key": key}, status_code=status
    )


class _Error(Exception):
    def __init__(self, response: HTMLResponse) -> None:
        self.response = response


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
        raise _Error(_message(request, "ai.need_location", 400))
    try:
        forecast, summary = await service.get_air(http, cache, place.lat, place.lon, now)
    except (UpstreamError, InsufficientDataError) as exc:
        raise _Error(_message(request, "errors.air_unavailable", 503)) from exc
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


@router.post("/chat", name="fragment_chat")
async def chat(
    body: ChatRequest,
    request: Request,
    http: Http,
    cache: CacheDep,
    now: Now,
    provider: Provider,
    throttle: ThrottleDep,
) -> HTMLResponse:
    if not throttle.allow(client_id(request)):
        return _message(request, "ai.throttled", 429)
    try:
        ctx = await _context(request, body.profile, http, cache, now)
    except _Error as err:
        return err.response
    locale = resolve_locale(request)
    t = translator(locale.code)
    fmt = Formatter(locale.lang, t)
    result = await chat_ai.answer(body.question, ctx, t, fmt, locale.code, provider, cache, now)
    return templates.TemplateResponse(
        request, "fragments/chat.html", {"result": result, "out": result.output}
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
    impacts = compute_impacts(ctx)
    rows = [
        {
            "est": est,
            "action": action,
            "count": max(0, min(body.counts.get(est.id, 0), tracker.MAX_LOGS)),
            "done_today": est.id in body.today,
        }
        for est in impacts
        if (action := action_for(est, t)) is not None
    ]
    return templates.TemplateResponse(
        request,
        "fragments/impact.html",
        {
            "rows": rows,
            "totals": tracker.totals(impacts, body.counts),
            "fmt": Formatter(locale.lang, t),
        },
    )


@router.post("/{kind}", name="fragment")
async def fragment(
    kind: Kind,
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
    result = await ai.generate(kind, ctx, impacts, t, locale.code, provider, cache)
    return templates.TemplateResponse(
        request,
        TEMPLATE[kind],
        {
            "result": result,
            "out": result.output,
            "impacts": {e.id: e for e in impacts},
            "fmt": Formatter(locale.lang, t),
            "day": body.day,
        },
    )
