"""AI-backed HTML fragments (plan, indoor hacks, alternatives).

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
from pydantic import BaseModel

from clearair import location as loc
from clearair.ai import service as ai
from clearair.ai.provider import Kind, LLMProvider
from clearair.ai.throttle import Throttle, client_id
from clearair.air import service
from clearair.air.openmeteo import UpstreamError
from clearair.air.summary import InsufficientDataError
from clearair.cache import Cache
from clearair.deps import get_cache, get_http, get_now, get_provider, get_throttle
from clearair.i18n import resolve_locale, translator
from clearair.i18n.formatting import Formatter
from clearair.impact.scenarios import compute_impacts, context_for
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
    profile: Profile
    day: Literal["today", "tomorrow"] = "today"


def _message(request: Request, key: str, status: int) -> HTMLResponse:
    return templates.TemplateResponse(
        request, "fragments/message.html", {"key": key}, status_code=status
    )


@router.post("/{kind}", name="fragment")
async def fragment(
    kind: Kind,
    body: FragmentRequest,
    request: Request,
    http: Annotated[httpx.AsyncClient, Depends(get_http)],
    cache: Annotated[Cache, Depends(get_cache)],
    now: Annotated[datetime, Depends(get_now)],
    provider: Annotated[LLMProvider | None, Depends(get_provider)],
    throttle: Annotated[Throttle, Depends(get_throttle)],
) -> HTMLResponse:
    if kind not in TEMPLATE:
        raise HTTPException(404)
    if not loc.is_same_origin(request):
        raise HTTPException(403)
    if not throttle.allow(client_id(request)):
        return _message(request, "ai.throttled", 429)
    place = loc.from_cookie(request)
    if place is None:
        return _message(request, "ai.need_location", 400)
    try:
        forecast, summary = await service.get_air(http, cache, place.lat, place.lon, now)
    except (UpstreamError, InsufficientDataError):
        return _message(request, "errors.air_unavailable", 503)

    ctx = context_for(body.profile, forecast, summary, place.cc.upper() if place.cc else None)
    if body.day == "tomorrow":
        ctx = context_for(
            body.profile, forecast, summary, ctx.country_code, ctx.day + timedelta(days=1)
        )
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
