"""Live AQI for many points at once (the map) and daily AQI history for one city.

Both come straight from Open-Meteo's air-quality API (CAMS). The map asks for the current US AQI
at the user's point, a ring of nearby points and a fixed list of major cities in ONE request;
history uses `past_days`. Results are cached briefly so the map stays cheap.
"""

import json
import logging
import math
from collections import defaultdict
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from clearair.air.openmeteo import AIR_QUALITY_URL, GEOCODING_URL, UpstreamError, _get_json
from clearair.air.service import round_coord
from clearair.cache import Cache

log = logging.getLogger(__name__)

MAP_TTL_S = 30 * 60
HISTORY_TTL_S = 3 * 60 * 60
MAX_HISTORY_DAYS = 30
_GAZETTEER_PATH = Path(__file__).with_name("places_gazetteer.json")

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


def _km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Approximate great-circle distance in km."""
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1 - a)))


def _load_gazetteer() -> tuple[tuple[str, float, float], ...]:
    if not _GAZETTEER_PATH.is_file():
        return CITIES
    rows = json.loads(_GAZETTEER_PATH.read_text(encoding="utf-8"))
    seen: set[str] = set()
    places: list[tuple[str, float, float]] = []
    for name, plat, plon in [*rows, *CITIES]:
        key = name.strip().lower()
        if key in seen:
            continue
        seen.add(key)
        places.append((str(name), float(plat), float(plon)))
    return tuple(places)


GAZETTEER = _load_gazetteer()


async def _live_region_places(
    http: httpx.AsyncClient, lat: float, lon: float
) -> list[tuple[str, float, float]]:
    """Best-effort lookup of real nearby towns/cities when sparse in the built-in gazetteer."""
    queries: list[str] = []
    try:
        r = await http.get(
            "https://api.bigdatacloud.net/data/reverse-geocode-client",
            params={"latitude": lat, "longitude": lon, "localityLanguage": "en"},
            follow_redirects=True,
            timeout=2.5,
        )
        if r.status_code == 200:
            d = r.json()
            for val in (d.get("principalSubdivision"), d.get("city"), d.get("locality")):
                if isinstance(val, str) and len(val.strip()) >= 2 and val.strip() not in queries:
                    queries.append(val.strip())
    except (httpx.HTTPError, ValueError, AttributeError):
        log.debug("Reverse geocoding unavailable for the nearby-air map")
    out: list[tuple[str, float, float]] = []
    for q in queries[:2]:
        try:
            geo = await http.get(
                GEOCODING_URL, params={"name": q, "count": 20, "language": "en"}, timeout=2.5
            )
            if geo.status_code == 200:
                for row in geo.json().get("results") or []:
                    if (
                        row.get("name")
                        and row.get("latitude") is not None
                        and row.get("longitude") is not None
                    ):
                        out.append(
                            (str(row["name"]), float(row["latitude"]), float(row["longitude"]))
                        )
        except (httpx.HTTPError, ValueError, TypeError, AttributeError):
            log.debug("Town geocoding unavailable for the nearby-air map")
    return out


async def _nearby_real_places(
    http: httpx.AsyncClient, lat: float, lon: float, limit: int = 12
) -> list[tuple[str, float, float, int]]:
    """Select well-spaced real cities, towns, villages, and landmarks near `(lat, lon)`."""
    candidates: list[tuple[float, str, float, float]] = []
    seen: set[str] = set()

    def _consider(name: str, plat: float, plon: float, max_km: float) -> None:
        dist = _km(lat, lon, plat, plon)
        if dist < 5.0 or dist > max_km:
            return
        k = name.strip().lower()
        if k in seen:
            return
        seen.add(k)
        candidates.append((dist, name, round(plat, 3), round(plon, 3)))

    for name, plat, plon in GAZETTEER:
        _consider(name, plat, plon, 135.0)

    if len(candidates) < 6:
        for name, plat, plon in await _live_region_places(http, lat, lon):
            _consider(name, plat, plon, 180.0)

    if len(candidates) < 4:
        for name, plat, plon in GAZETTEER:
            _consider(name, plat, plon, 20000.0)

    candidates.sort(key=lambda item: item[0])
    picked: list[tuple[str, float, float, int]] = []
    for min_sep in (9.0, 4.0, 0.0):
        for dist, name, plat, plon in candidates:
            if any(p[0] == name for p in picked):
                continue
            if min_sep > 0 and any(_km(plat, plon, p[1], p[2]) < min_sep for p in picked):
                continue
            picked.append((name, plat, plon, max(1, round(dist))))
            if len(picked) >= limit:
                return picked
    return picked


LEVEL_TOPS = (50, 100, 150, 200, 300)  # US AQI category upper bounds; above 300 is level 5


def _level(aqi: int) -> int:
    return next((i for i, top in enumerate(LEVEL_TOPS) if aqi <= top), 5)


def _point(
    name: str,
    kind: str,
    lat: float,
    lon: float,
    current: dict[str, Any],
    distance_km: int | None = None,
) -> dict[str, Any]:
    raw = current.get("us_aqi")
    aqi = round(raw) if isinstance(raw, (int, float)) else None
    out: dict[str, Any] = {
        "name": name,
        "kind": kind,
        "lat": lat,
        "lon": lon,
        "aqi": aqi,
        "pm25": current.get("pm2_5"),
        "level": _level(aqi) if aqi is not None else None,
    }
    if distance_km is not None:
        out["distance_km"] = distance_km
    return out


async def air_map(http: httpx.AsyncClient, cache: Cache, lat: float, lon: float) -> dict[str, Any]:
    lat, lon = round_coord(lat), round_coord(lon)
    key = f"airmap:v2:{lat}:{lon}"
    if cached := await cache.get(key):
        return dict(json.loads(cached))
    points: list[tuple[str, str, float, float, int | None]] = [("you", "you", lat, lon, None)]
    for name, p_lat, p_lon, dist_km in await _nearby_real_places(http, lat, lon):
        points.append((name, "nearby", p_lat, p_lon, dist_km))
    points += [(n, "city", c_lat, c_lon, None) for n, c_lat, c_lon in CITIES]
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
        _point(name, kind, p_lat, p_lon, row.get("current") or {}, dist_km)
        for (name, kind, p_lat, p_lon, dist_km), row in zip(points, rows, strict=True)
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
