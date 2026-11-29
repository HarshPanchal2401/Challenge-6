"""Server-rendered pages."""

import logging
from datetime import datetime
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import ValidationError

from clearair import location as loc
from clearair.ai import chat as chat_ai
from clearair.air import service
from clearair.air.openmeteo import UpstreamError
from clearair.air.summary import AirSummary, InsufficientDataError, air_drivers
from clearair.cache import Cache
from clearair.config import get_settings
from clearair.deps import get_cache, get_http, get_now
from clearair.i18n import LOCALE_COOKIE, LOCALES, resolve_locale, translator
from clearair.i18n.formatting import Formatter
from clearair.knowledge import retrieve
from clearair.profile import CommuteMode, Condition, CookingFuel, HeatingFuel
from clearair.ui import today as today_view
from clearair.ui.charts import build_pm_chart
from clearair.ui.navigation import PAGES, Page, is_enabled
from clearair.ui.templating import templates

log = logging.getLogger(__name__)
router = APIRouter(default_response_class=HTMLResponse)

Http = Annotated[httpx.AsyncClient, Depends(get_http)]
CacheDep = Annotated[Cache, Depends(get_cache)]
Now = Annotated[datetime, Depends(get_now)]
SearchQuery = Annotated[str, Query(max_length=80)]

# Pages that are fully implemented; the rest render a placeholder until their phase lands.
IMPLEMENTED = {
    "dashboard",
    "plan",
    "indoor",
    "alternatives",
    "chat",
    "impact",
    "community",
    "onboarding",
    "settings",
    "family",
}


async def _load_air_full(
    http: httpx.AsyncClient, cache: Cache, place: loc.SavedLocation, now: datetime
) -> tuple[Any, AirSummary | None, str | None]:
    """Fetch forecast and summary; on failure return an error key."""
    try:
        forecast, summary = await service.get_air(http, cache, place.lat, place.lon, now)
        return forecast, summary, None
    except UpstreamError:
        log.warning("Air-quality data unavailable for %s,%s", place.lat, place.lon, exc_info=True)
        return None, None, "unavailable"
    except InsufficientDataError:
        return None, None, "insufficient"


async def _load_air(
    http: httpx.AsyncClient, cache: Cache, place: loc.SavedLocation, now: datetime
) -> tuple[AirSummary | None, str | None]:
    """Fetch the summary; on failure return an error key so the page shows a friendly state."""
    _, summary, err = await _load_air_full(http, cache, place, now)
    return summary, err


def _formatter(request: Request) -> Formatter:
    locale = resolve_locale(request)
    return Formatter(locale.lang, translator(locale.code))


@router.get("/", name="landing")
async def landing(request: Request, http: Http, cache: CacheDep, now: Now) -> HTMLResponse:
    place = loc.from_cookie(request) or loc.from_platform_headers(request)
    summary, error = await _load_air(http, cache, place, now) if place else (None, None)
    return templates.TemplateResponse(
        request, "pages/landing.html", {"place": place, "summary": summary, "error": error}
    )


@router.get("/dashboard", name="dashboard")
async def dashboard(request: Request, http: Http, cache: CacheDep, now: Now) -> HTMLResponse:
    place = loc.from_cookie(request)
    if place is None:
        return templates.TemplateResponse(
            request, "pages/location.html", {"query": "", "results": None, "next": "/dashboard"}
        )
    forecast, summary, error = await _load_air_full(http, cache, place, now)
    fmt = _formatter(request)
    today = today_view.build(summary, now, False, fmt.t, fmt) if summary else None
    chart = build_pm_chart(summary, fmt) if summary else None
    drivers = air_drivers(forecast, summary) if forecast and summary else None
    return templates.TemplateResponse(
        request,
        "pages/dashboard.html",
        {
            "place": place,
            "summary": summary,
            "error": error,
            "today": today,
            "chart": chart,
            "drivers": drivers,
        },
    )


# ------------------------------------------------------------------ location --


async def _search(
    http: httpx.AsyncClient, cache: Cache, request: Request, q: str
) -> list[Any] | None:
    q = q.strip()
    if len(q) < 2:
        return None
    try:
        return await service.search_places(http, cache, q, resolve_locale(request).code)
    except UpstreamError:
        log.warning("Geocoding unavailable", exc_info=True)
        return []


@router.get("/location", name="location")
async def location_page(
    request: Request, http: Http, cache: CacheDep, q: SearchQuery = "", next: str = "/dashboard"
) -> HTMLResponse:
    results = await _search(http, cache, request, q)
    return templates.TemplateResponse(
        request,
        "pages/location.html",
        {"query": q, "results": results, "next": loc.safe_next(next)},
    )


@router.get("/location/results", name="location_results")
async def location_results(
    request: Request, http: Http, cache: CacheDep, q: SearchQuery = "", next: str = "/dashboard"
) -> HTMLResponse:
    """HTML fragment for search-as-you-type (progressive enhancement)."""
    results = await _search(http, cache, request, q)
    return templates.TemplateResponse(
        request,
        "partials/location_results.html",
        {"query": q, "results": results, "next": loc.safe_next(next)},
    )


@router.post("/location", name="location_save")
async def location_save(
    request: Request,
    lat: Annotated[float, Form()],
    lon: Annotated[float, Form()],
    name: Annotated[str, Form(max_length=80)] = "",
    region: Annotated[str, Form(max_length=80)] = "",
    country: Annotated[str, Form(max_length=80)] = "",
    cc: Annotated[str, Form(max_length=2)] = "",
    source: Annotated[str, Form()] = "search",
    next: Annotated[str, Form()] = "/dashboard",
) -> RedirectResponse:
    if not loc.is_same_origin(request):
        raise HTTPException(403)
    try:
        place = loc.SavedLocation(
            lat=lat,
            lon=lon,
            name=name or translator(resolve_locale(request).code)("location.my_location"),
            region=region or None,
            country=country or None,
            cc=cc or None,
            source="device" if source == "device" else "ip" if source == "ip" else "search",
        )
    except ValidationError as exc:
        raise HTTPException(422, "Invalid location") from exc
    response = RedirectResponse(loc.safe_next(next), status_code=303)
    loc.save(response, request, place)
    return response


# ------------------------------------------------------------- AI pages, setup --

AI_PAGES = {"plan": "plan", "indoor": "hacks", "alternatives": "alternatives"}
PAGE_BY_KEY = {p.key: p for p in PAGES}


def _register_ai_page(key: str, kind: str) -> None:
    page = PAGE_BY_KEY[key]

    async def view(request: Request) -> HTMLResponse:
        place = loc.from_cookie(request)
        if place is None:
            return templates.TemplateResponse(
                request, "pages/location.html", {"query": "", "results": None, "next": page.path}
            )
        return templates.TemplateResponse(
            request, "pages/ai_page.html", {"page": page, "kind": kind, "place": place}
        )

    router.add_api_route(page.path, view, methods=["GET"], name=key)


for _key, _kind in AI_PAGES.items():
    _register_ai_page(_key, _kind)


def _needs_place(key: str, template: str, extra: dict[str, Any] | None = None) -> None:
    page = PAGE_BY_KEY[key]

    async def view(request: Request) -> HTMLResponse:
        place = loc.from_cookie(request)
        if place is None:
            return templates.TemplateResponse(
                request, "pages/location.html", {"query": "", "results": None, "next": page.path}
            )
        return templates.TemplateResponse(
            request,
            template,
            {
                "page": page,
                "place": place,
                "ai_on": getattr(request.app.state, "provider", None) is not None,
                **(extra or {}),
            },
        )

    router.add_api_route(page.path, view, methods=["GET"], name=key)


_needs_place("chat", "pages/chat.html", {"starters": chat_ai.STARTERS})
_needs_place("impact", "pages/impact.html")


def _family_page(request: Request, key: str) -> HTMLResponse:
    """My family (also serves /onboarding): everything optional, saved on the device."""
    return templates.TemplateResponse(
        request,
        "pages/family.html",
        {
            "page": PAGE_BY_KEY[key],
            "place": loc.from_cookie(request),
            "heating": [f.value for f in HeatingFuel if f != HeatingFuel.DISTRICT],
            "cooking": [f.value for f in CookingFuel],
            "commute": [m.value for m in CommuteMode],
            "conditions": [c.value for c in Condition],
            "sealing": ["good", "average", "poor"],
            "ventilation": ["closed", "morning_evening", "often_open"],
            "budgets": ["tight", "moderate", "comfortable"],
            "exercise_freq": ["none", "weekly", "daily"],
            "exercise_times": ["morning", "afternoon", "evening"],
            "activity_kinds": [
                "office_school",
                "morning_walk",
                "exercise",
                "outdoor_sports",
                "commute",
                "shopping_errands",
            ],
        },
    )


@router.get("/onboarding", name="onboarding")
async def onboarding(request: Request) -> HTMLResponse:
    return _family_page(request, "onboarding")


@router.get("/family", name="family")
async def family(request: Request) -> HTMLResponse:
    return _family_page(request, "family")


@router.get("/settings", name="settings")
async def settings_page(request: Request) -> HTMLResponse:
    """Location, theme, language and privacy."""
    return templates.TemplateResponse(
        request,
        "pages/settings.html",
        {"page": PAGE_BY_KEY["settings"], "place": loc.from_cookie(request)},
    )


@router.post("/settings/clear", name="settings_clear")
async def settings_clear(request: Request) -> Response:
    """Forget the saved location (the profile itself is cleared by the browser)."""
    if not loc.is_same_origin(request):
        raise HTTPException(403)
    response = Response(status_code=204)
    loc.clear(response)
    response.delete_cookie(LOCALE_COOKIE, samesite="lax")
    return response


@router.post("/settings/locale", name="settings_locale")
async def settings_locale(
    request: Request,
    lang: Annotated[str, Form()] = "en",
    next: Annotated[str, Form()] = "/settings",
) -> RedirectResponse:
    """Persist the user's preferred interface language in a first-party cookie."""
    if not loc.is_same_origin(request):
        raise HTTPException(403)
    code = lang if lang in LOCALES and lang in ("en", "hi", "gu") else "en"
    response = RedirectResponse(loc.safe_next(next, "/settings"), status_code=303)
    secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    response.set_cookie(
        LOCALE_COOKIE,
        code,
        max_age=loc.COOKIE_MAX_AGE,
        httponly=False,
        samesite="lax",
        secure=secure,
    )
    return response


# ----------------------------------------------------------------- community --

COMMUNITY_KITS = (
    {"key": "guide", "icon": "printer"},
    {"key": "walking_bus", "icon": "users"},
    {"key": "school", "icon": "school"},
    {"key": "burning", "icon": "mail"},
)


@router.get("/community", name="community")
async def community(request: Request, http: Http, cache: CacheDep, now: Now) -> HTMLResponse:
    """Toolkits to act together; the family guide uses today's live cleanest window & AQI."""
    place = loc.from_cookie(request)
    best = None
    summary = None
    school_window = None
    generated_date = now.date()
    fmt = _formatter(request)
    if place is not None:
        summary, _ = await _load_air(http, cache, place, now)
        if summary:
            best = today_view.build(summary, now, False, fmt.t, fmt).best
            generated_date = fmt.local_date(now, summary.timezone)
            school_window = next(
                (
                    w for w in summary.windows
                    if w.kind == "outdoor" and w.end > now
                    and fmt.local_date(w.start, summary.timezone) == generated_date
                ),
                None,
            )
    country = place.cc.upper() if place and place.cc else None
    refs = [r.to_citation() for r in retrieve("school outdoor burning family smog", country_code=country, limit=3)]
    return templates.TemplateResponse(
        request,
        "pages/community.html",
        {
            "page": PAGE_BY_KEY["community"],
            "place": place,
            "best": best,
            "summary": summary,
            "generated_date": generated_date.isoformat(),
            "school_window": school_window,
            "refs": refs,
            "kits": COMMUNITY_KITS,
        },
    )


# --------------------------------------------------------------- placeholders --


def _register_placeholder(page: Page) -> None:
    """Each app section starts as a placeholder and is replaced as its phase lands."""

    async def view(request: Request) -> HTMLResponse:
        if not is_enabled(page, get_settings()):
            raise HTTPException(status_code=404)
        return templates.TemplateResponse(request, "pages/placeholder.html", {"page": page})

    router.add_api_route(page.path, view, methods=["GET"], name=page.key)


for _page in PAGES:
    if _page.key not in IMPLEMENTED:
        _register_placeholder(_page)
