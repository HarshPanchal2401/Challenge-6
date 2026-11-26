"""Air-quality service: cached Open-Meteo fetches -> deterministic summary.

The raw forecast is cached (keyed by coordinates rounded to 0.1°, roughly 11 km, which
matches the model grid and avoids storing precise locations). The summary depends on the
current time, so it is recomputed per request; that is cheap.
"""

import json
from datetime import UTC, datetime

import httpx
from pydantic import TypeAdapter

from clearair.air import openmeteo
from clearair.air.models import Forecast, Place
from clearair.air.summary import AirSummary, summarize
from clearair.cache import Cache, get_or_fetch

FORECAST_FRESH_S = 30 * 60
FORECAST_STALE_S = 6 * 60 * 60
GEOCODE_TTL_S = 7 * 24 * 60 * 60
COORD_PRECISION = 1  # decimal places (0.1°)

_places = TypeAdapter(list[Place])


def round_coord(value: float) -> float:
    return round(value, COORD_PRECISION)


def forecast_key(latitude: float, longitude: float) -> str:
    return f"air:v1:{round_coord(latitude):.1f}:{round_coord(longitude):.1f}"


async def get_summary(
    client: httpx.AsyncClient,
    cache: Cache,
    latitude: float,
    longitude: float,
    now: datetime | None = None,
) -> AirSummary:
    return (await get_air(client, cache, latitude, longitude, now))[1]


async def get_air(
    client: httpx.AsyncClient,
    cache: Cache,
    latitude: float,
    longitude: float,
    now: datetime | None = None,
) -> tuple[Forecast, AirSummary]:
    """Raises `openmeteo.UpstreamError` (nothing cached) or `InsufficientDataError`."""
    now = now or datetime.now(UTC)
    lat, lon = round_coord(latitude), round_coord(longitude)

    async def fetch() -> str:
        forecast = await openmeteo.fetch_forecast(client, lat, lon)
        return forecast.model_dump_json()

    fetched = await get_or_fetch(
        cache,
        forecast_key(lat, lon),
        fetch,
        fresh_ttl=FORECAST_FRESH_S,
        stale_ttl=FORECAST_STALE_S,
        now=now,
    )
    forecast = Forecast.model_validate_json(fetched.data)
    summary = summarize(forecast, now, fetched_at=fetched.fetched_at, stale=fetched.stale)
    return forecast, summary


async def search_places(
    client: httpx.AsyncClient, cache: Cache, query: str, language: str = "en"
) -> list[Place]:
    normalized = " ".join(query.split()).casefold()
    key = f"geo:v1:{language}:{normalized}"
    cached = await cache.get(key)
    if cached is not None:
        return _places.validate_json(cached)
    places = await openmeteo.geocode(client, normalized, language)
    await cache.set(key, json.dumps([p.model_dump() for p in places]), GEOCODE_TTL_S)
    return places
