"""JSON API. Later phases add plan, hacks, alternatives and chat routes."""

from datetime import datetime
from typing import Annotated, Any, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel

from clearair import __version__
from clearair.air import live, service
from clearair.air.models import Place
from clearair.air.openmeteo import UpstreamError
from clearair.air.summary import AirSummary, InsufficientDataError
from clearair.cache import Cache
from clearair.config import get_settings
from clearair.deps import get_cache, get_http, get_now
from clearair.i18n import LOCALES

router = APIRouter(prefix="/api", tags=["api"])

Http = Annotated[httpx.AsyncClient, Depends(get_http)]
CacheDep = Annotated[Cache, Depends(get_cache)]
Now = Annotated[datetime, Depends(get_now)]


class Health(BaseModel):
    status: Literal["ok"] = "ok"
    version: str
    ai_mode: Literal["groq", "gemini", "mock"]


def _ai_mode() -> Literal["groq", "gemini", "mock"]:
    settings = get_settings()
    return settings.ai_provider if settings.ai_enabled else "mock"


@router.get("/health")
async def health() -> Health:
    """Liveness check. Reports whether AI runs against Groq or the mock provider."""
    return Health(version=__version__, ai_mode=_ai_mode())


@router.get("/geocode")
async def geocode(
    http: Http,
    cache: CacheDep,
    response: Response,
    q: Annotated[str, Query(min_length=2, max_length=80)],
    lang: Annotated[str, Query(pattern="^[a-z]{2}$")] = "en",
) -> list[Place]:
    """City search (Open-Meteo geocoding). Results are cached for a week."""
    try:
        places = await service.search_places(http, cache, q, lang if lang in LOCALES else "en")
    except UpstreamError as exc:
        raise HTTPException(503, "City search is unavailable right now.") from exc
    response.headers["Cache-Control"] = "public, max-age=86400"
    return places


@router.get("/air-quality")
async def air_quality(
    http: Http,
    cache: CacheDep,
    now: Now,
    response: Response,
    lat: Annotated[float, Query(ge=-90, le=90)],
    lon: Annotated[float, Query(ge=-180, le=180)],
) -> AirSummary:
    """Current indices, headline, best windows and 48-hour chart series for a point.

    Coordinates are rounded to 0.1° (about 11 km) before use or caching.
    """
    try:
        summary = await service.get_summary(http, cache, lat, lon, now)
    except UpstreamError as exc:
        raise HTTPException(503, "Air-quality data is unavailable right now.") from exc
    except InsufficientDataError as exc:
        raise HTTPException(503, "Not enough recent data for this location.") from exc
    response.headers["Cache-Control"] = "private, max-age=300"
    return summary


@router.get("/air-map")
async def air_map(
    http: Http,
    cache: CacheDep,
    response: Response,
    lat: Annotated[float, Query(ge=-90, le=90)],
    lon: Annotated[float, Query(ge=-180, le=180)],
) -> dict[str, Any]:
    """Live US AQI at your point, a ring of nearby points and major cities (for the map)."""
    try:
        result = await live.air_map(http, cache, lat, lon)
    except UpstreamError as exc:
        raise HTTPException(503, "Air-quality data is unavailable right now.") from exc
    response.headers["Cache-Control"] = "private, max-age=600"
    return result


@router.get("/air-history")
async def air_history(
    http: Http,
    cache: CacheDep,
    response: Response,
    lat: Annotated[float, Query(ge=-90, le=90)],
    lon: Annotated[float, Query(ge=-180, le=180)],
    days: Annotated[int, Query(ge=1, le=live.MAX_HISTORY_DAYS)] = 7,
) -> dict[str, Any]:
    """Daily average and peak US AQI for the city over the last `days` days."""
    try:
        result = await live.history(http, cache, lat, lon, days)
    except UpstreamError as exc:
        raise HTTPException(503, "Air-quality data is unavailable right now.") from exc
    response.headers["Cache-Control"] = "private, max-age=1800"
    return result
