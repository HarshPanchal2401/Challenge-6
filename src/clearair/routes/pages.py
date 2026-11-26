"""Server-rendered pages."""

import logging
from datetime import datetime
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import ValidationError

from clearair import location as loc
from clearair.air import service
from clearair.air.openmeteo import UpstreamError
from clearair.air.summary import AirSummary, InsufficientDataError
from clearair.cache import Cache
from clearair.config import get_settings
from clearair.deps import get_cache, get_http, get_now
from clearair.i18n import resolve_locale, translator
from clearair.i18n.formatting import Formatter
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
IMPLEMENTED = {"dashboard"}


async def _load_air(
    http: httpx.AsyncClient, cache: Cache, place: loc.SavedLocation, now: datetime
) -> tuple[AirSummary | None, str | None]:
    """Fetch the summary; on failure return an error key so the page shows a friendly state."""
    try:
        return await service.get_summary(http, cache, place.lat, place.lon, now), None
    except UpstreamError:
        log.warning("Air-quality data unavailable for %s,%s", place.lat, place.lon, exc_info=True)
        return None, "unavailable"
    except InsufficientDataError:
        return None, "insufficient"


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
    summary, error = await _load_air(http, cache, place, now)
    chart = build_pm_chart(summary, _formatter(request)) if summary else None
    return templates.TemplateResponse(
        request,
        "pages/dashboard.html",
        {"place": place, "summary": summary, "error": error, "chart": chart},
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
            source="device" if source == "device" else "ip" if source == "ip" else "search",
        )
    except ValidationError as exc:
        raise HTTPException(422, "Invalid location") from exc
    response = RedirectResponse(loc.safe_next(next), status_code=303)
    loc.save(response, request, place)
    return response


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
