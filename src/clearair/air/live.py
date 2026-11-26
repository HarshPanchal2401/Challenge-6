"""Live AQI for many points at once (the map) and daily AQI history for one city.

Both come straight from Open-Meteo's air-quality API (CAMS). The map asks for the current US AQI
at the user's point, a ring of nearby points and a fixed list of major cities in ONE request;
history uses `past_days`. Results are cached briefly so the map stays cheap.
"""

import json
import math
from collections import defaultdict
from datetime import UTC, date, datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from clearair.air.openmeteo import AIR_QUALITY_URL, UpstreamError, _get_json
from clearair.air.service import round_coord
from clearair.cache import Cache

MAP_TTL_S = 30 * 60
HISTORY_TTL_S = 3 * 60 * 60
MAX_HISTORY_DAYS = 30

# Major cities shown on the map (name, lat, lon). Spread across regions with winter smog
# and some clean-air comparisons.
CITIES: tuple[tuple[str, float, float], ...] = (
    ("Delhi", 28.61, 77.21),
    ("Mumbai", 19.08, 72.88),
    ("Kolkata", 22.57, 88.36),
    ("Chennai", 13.08, 80.27),
    ("Bengaluru", 12.97, 77.59),
    ("Lucknow", 26.85, 80.95),
    ("Patna", 25.59, 85.14),
    ("Ahmedabad", 23.02, 72.57),
    ("Lahore", 31.55, 74.34),
    ("Karachi", 24.86, 67.01),
    ("Dhaka", 23.81, 90.41),
    ("Kathmandu", 27.72, 85.32),
    ("Beijing", 39.90, 116.41),
    ("Shanghai", 31.23, 121.47),
    ("Ulaanbaatar", 47.89, 106.91),
    ("Bangkok", 13.76, 100.50),
    ("Hanoi", 21.03, 105.85),
    ("Jakarta", -6.21, 106.85),
    ("Seoul", 37.57, 126.98),
    ("Tokyo", 35.68, 139.69),
    ("Dubai", 25.20, 55.27),
    ("Cairo", 30.04, 31.24),
    ("Lagos", 6.52, 3.38),
    ("Warsaw", 52.23, 21.01),
    ("Krakow", 50.06, 19.94),
    ("London", 51.51, -0.13),
    ("Paris", 48.86, 2.35),
    ("Istanbul", 41.01, 28.98),
    ("New York", 40.71, -74.01),
    ("Los Angeles", 34.05, -118.24),
    ("Mexico City", 19.43, -99.13),
    ("São Paulo", -23.55, -46.63),
    ("Sydney", -33.87, 151.21),
)

# Nearby ring: 8 compass directions at two distances (km).
DIRECTIONS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
RINGS_KM = (15, 40)


def _offset(lat: float, lon: float, bearing_deg: float, km: float) -> tuple[float, float]:
    dlat = km / 111.0 * math.cos(math.radians(bearing_deg))
    dlon = (
        km / (111.0 * max(0.2, math.cos(math.radians(lat)))) * math.sin(math.radians(bearing_deg))
    )
    return round(lat + dlat, 3), round(lon + dlon, 3)


LEVEL_TOPS = (50, 100, 150, 200, 300)  # US AQI category upper bounds; above 300 is level 5


def _level(aqi: int) -> int:
    return next((i for i, top in enumerate(LEVEL_TOPS) if aqi <= top), 5)


def _point(name: str, kind: str, lat: float, lon: float, current: dict[str, Any]) -> dict[str, Any]:
    raw = current.get("us_aqi")
    aqi = round(raw) if isinstance(raw, (int, float)) else None
    return {
        "name": name,
        "kind": kind,
        "lat": lat,
        "lon": lon,
        "aqi": aqi,
        "pm25": current.get("pm2_5"),
        "level": _level(aqi) if aqi is not None else None,
    }


async def air_map(http: httpx.AsyncClient, cache: Cache, lat: float, lon: float) -> dict[str, Any]:
    lat, lon = round_coord(lat), round_coord(lon)
    key = f"airmap:v1:{lat}:{lon}"
    if cached := await cache.get(key):
        return dict(json.loads(cached))
    points: list[tuple[str, str, float, float]] = [("you", "you", lat, lon)]
    for km in RINGS_KM:
        for i, d in enumerate(DIRECTIONS):
            p_lat, p_lon = _offset(lat, lon, i * 45, km)
            points.append((f"{km} km {d}", "nearby", p_lat, p_lon))
    points += [(n, "city", c_lat, c_lon) for n, c_lat, c_lon in CITIES]
    data = await _get_json(
        http,
        AIR_QUALITY_URL,
        {
            "latitude": ",".join(str(p[2]) for p in points),
            "longitude": ",".join(str(p[3]) for p in points),
            "current": "us_aqi,pm2_5",
        },
    )
    rows = data if isinstance(data, list) else [data]
    if len(rows) != len(points):
        raise UpstreamError("air map: unexpected number of locations")
    out = [
        _point(name, kind, p_lat, p_lon, row.get("current") or {})
        for (name, kind, p_lat, p_lon), row in zip(points, rows, strict=True)
    ]
    result = {"points": out, "updated": datetime.now(UTC).isoformat()}
    await cache.set(key, json.dumps(result), MAP_TTL_S)
    return result


async def history(
    http: httpx.AsyncClient, cache: Cache, lat: float, lon: float, days: int
) -> dict[str, Any]:
    """Daily mean and max US AQI for the last `days` full days plus today so far."""
    days = max(1, min(days, MAX_HISTORY_DAYS))
    lat, lon = round_coord(lat), round_coord(lon)
    key = f"airhist:v1:{lat}:{lon}:{days}"
    if cached := await cache.get(key):
        return dict(json.loads(cached))
    data = await _get_json(
        http,
        AIR_QUALITY_URL,
        {
            "latitude": lat,
            "longitude": lon,
            "hourly": "us_aqi",
            "past_days": days,
            "forecast_days": 1,
            "timezone": "auto",
            "timeformat": "unixtime",
        },
    )
    tz = ZoneInfo(data.get("timezone") or "UTC")
    hourly = data.get("hourly") or {}
    now = datetime.now(UTC).timestamp()
    by_day: dict[date, list[float]] = defaultdict(list)
    for ts, v in zip(hourly.get("time", []), hourly.get("us_aqi", []), strict=False):
        if v is None or ts > now:
            continue
        by_day[datetime.fromtimestamp(ts, tz).date()].append(float(v))
    result = {
        "days": [
            {"date": d.isoformat(), "avg": round(sum(vs) / len(vs)), "max": round(max(vs))}
            for d, vs in sorted(by_day.items())
            if vs
        ][-(days + 1) :]
    }
    await cache.set(key, json.dumps(result), HISTORY_TTL_S)
    return result
