"""Open-Meteo clients: air quality (CAMS), weather forecast, and geocoding. Free, no API key.

Open-Meteo's free API is for non-commercial use; attribution to Open-Meteo and the CAMS
data provider is required (see the site footer). Times are requested as Unix timestamps
(UTC) so daylight-saving changes inside the forecast window can't misalign hours.
"""

import asyncio
import logging
from datetime import UTC, datetime
from typing import Any

import httpx
from pydantic import BaseModel, ValidationError

from clearair.air.models import Forecast, HourlyAir, Place

log = logging.getLogger(__name__)

AIR_QUALITY_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
WEATHER_URL = "https://api.open-meteo.com/v1/forecast"
GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"

PAST_DAYS = 1  # NowCast needs 12 h of history; India NAQI needs a 24 h mean.
FORECAST_DAYS = 3  # Always covers the next 48 hours.

# Open-Meteo variable -> HourlyAir field.
AIR_VARIABLES: dict[str, str] = {
    "pm2_5": "pm2_5",
    "pm10": "pm10",
    "nitrogen_dioxide": "no2",
    "ozone": "o3",
    "sulphur_dioxide": "so2",
    "carbon_monoxide": "co",
    "us_aqi_ozone": "us_aqi_o3",
    "us_aqi_nitrogen_dioxide": "us_aqi_no2",
    "us_aqi_sulphur_dioxide": "us_aqi_so2",
    "us_aqi_carbon_monoxide": "us_aqi_co",
    "european_aqi": "european_aqi",
}
WEATHER_VARIABLES: dict[str, str] = {
    "temperature_2m": "temperature_c",
    "wind_speed_10m": "wind_speed_ms",
    "precipitation": "precipitation_mm",
    "boundary_layer_height": "boundary_layer_m",
}


class UpstreamError(Exception):
    """Open-Meteo was unreachable or returned something we couldn't use."""


class _HourlyResponse(BaseModel):
    latitude: float
    longitude: float
    timezone: str
    hourly: dict[str, list[Any]]


async def _get_json(client: httpx.AsyncClient, url: str, params: dict[str, Any]) -> Any:
    try:
        response = await client.get(url, params=params)
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise UpstreamError(f"{url}: {exc}") from exc


def _parse_hourly(
    payload: Any, variables: dict[str, str]
) -> tuple[_HourlyResponse, dict[int, dict[str, Any]]]:
    try:
        data = _HourlyResponse.model_validate(payload)
    except ValidationError as exc:
        raise UpstreamError(f"unexpected response shape: {exc}") from exc
    times = data.hourly.get("time", [])
    rows: dict[int, dict[str, Any]] = {int(t): {} for t in times}
    for api_name, field in variables.items():
        series = data.hourly.get(api_name)
        if series is None or len(series) != len(times):
            continue
        for t, value in zip(times, series, strict=True):
            rows[int(t)][field] = value
    return data, rows


async def fetch_forecast(client: httpx.AsyncClient, latitude: float, longitude: float) -> Forecast:
    """Fetch and merge hourly air quality and weather for a point.

    Air quality is required; weather is best-effort context (the forecast is still
    useful without it, so a weather failure is logged rather than raised).
    """
    common = {
        "latitude": latitude,
        "longitude": longitude,
        "timezone": "auto",
        "timeformat": "unixtime",
        "past_days": PAST_DAYS,
        "forecast_days": FORECAST_DAYS,
    }
    air_task = _get_json(client, AIR_QUALITY_URL, {**common, "hourly": ",".join(AIR_VARIABLES)})
    weather_task = _get_json(
        client,
        WEATHER_URL,
        {**common, "hourly": ",".join(WEATHER_VARIABLES), "wind_speed_unit": "ms"},
    )
    results: tuple[Any, Any] = await asyncio.gather(air_task, weather_task, return_exceptions=True)
    air_payload, weather_payload = results
    if isinstance(air_payload, BaseException):
        raise (
            air_payload
            if isinstance(air_payload, UpstreamError)
            else UpstreamError(str(air_payload))
        )

    air, air_rows = _parse_hourly(air_payload, AIR_VARIABLES)
    weather_rows: dict[int, dict[str, Any]] = {}
    if isinstance(weather_payload, BaseException):
        log.warning("Weather forecast unavailable: %s", weather_payload)
    else:
        try:
            _, weather_rows = _parse_hourly(weather_payload, WEATHER_VARIABLES)
        except UpstreamError as exc:
            log.warning("Weather forecast unusable: %s", exc)

    hours = [
        HourlyAir(time=datetime.fromtimestamp(ts, tz=UTC), **row, **weather_rows.get(ts, {}))
        for ts, row in sorted(air_rows.items())
    ]
    if not hours:
        raise UpstreamError("air-quality response contained no hours")
    return Forecast(
        latitude=air.latitude,
        longitude=air.longitude,
        timezone=air.timezone,
        hours=hours,
        weather_available=bool(weather_rows),
    )


async def geocode(
    client: httpx.AsyncClient, query: str, language: str = "en", count: int = 6
) -> list[Place]:
    """Search places by name. Returns [] when nothing matches."""
    payload = await _get_json(
        client,
        GEOCODING_URL,
        {"name": query, "count": count, "language": language, "format": "json"},
    )
    results = payload.get("results", []) if isinstance(payload, dict) else []
    places: list[Place] = []
    for item in results:
        try:
            places.append(Place.model_validate(item))
        except ValidationError:
            log.debug("Skipping malformed geocoding result: %r", item)
    return places
