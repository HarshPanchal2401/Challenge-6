"""Turn a raw forecast into what the dashboard shows: current indices, headline, windows, chart.

Everything here is deterministic. The headline is rule-based (Phase 5 may polish the
wording with a small LLM, but this remains the fallback and the source of the facts).

Current US AQI follows EPA practice for real-time reporting: PM2.5 and PM10 use the
NowCast of the last 12 hours; gases use Open-Meteo's sub-indices. The overall AQI is the
highest sub-index and that pollutant is "dominant".
"""

from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from enum import StrEnum
from statistics import fmean
from typing import Literal

from pydantic import BaseModel

from clearair.air import aqi_convert as aqi
from clearair.air.aqi_convert import AqiValue, Pollutant, Scale
from clearair.air.best_windows import Window, best_outdoor_windows, best_ventilation_windows
from clearair.air.models import Forecast, HourlyAir

HOUR = timedelta(hours=1)
CHART_HOURS = 48
HEADLINE_LOOKAHEAD_H = 18
HEADLINE_SUSTAIN_H = 2  # a change must last this long to be worth mentioning
NAQI_WINDOW_H = 24
NAQI_MIN_VALID_H = 16  # CPCB: at least 16 hours of data for a 24-hour sub-index
# Heuristics used only to choose headline wording (never shown as numbers):
WIND_PICKUP_RATIO = 1.5  # wind at least 1.5x the recent mean ...
WIND_PICKUP_MIN_MS = 2.0  # ... and at least a light breeze
STAGNANT_WIND_MS = 1.5  # winter smog builds up in near-calm air ...
STAGNANT_BLH_M = 500.0  # ... under a shallow mixing layer (temperature inversion)

# When sub-indices tie, report the pollutant most relevant to winter smog.
_POLLUTANT_PRIORITY = (
    Pollutant.PM25,
    Pollutant.PM10,
    Pollutant.NO2,
    Pollutant.O3,
    Pollutant.SO2,
    Pollutant.CO,
)


class IndexReading(BaseModel):
    scale: Scale
    value: int
    level: int
    category: str
    display: str
    open_ended: bool = False

    @classmethod
    def of(cls, v: AqiValue) -> "IndexReading":
        return cls(
            scale=v.scale,
            value=v.value,
            level=v.level,
            category=v.category,
            display=v.display,
            open_ended=v.open_ended,
        )


class CurrentAir(BaseModel):
    time: datetime
    us: IndexReading
    eu: IndexReading | None
    naqi: IndexReading | None
    dominant: Pollutant
    pm2_5: float | None  # this hour's concentration, µg/m³
    pm2_5_nowcast: float | None
    temperature_c: float | None
    wind_speed_ms: float | None


class HeadlineKind(StrEnum):
    IMPROVING = "improving"
    IMPROVING_WIND = "improving_wind"
    WORSENING = "worsening"
    WORSENING_STAGNANT = "worsening_stagnant"
    STEADY = "steady"


class Headline(BaseModel):
    kind: HeadlineKind
    level: int  # current US level, phrased as the category name
    start: datetime | None = None
    end: datetime | None = None


class WindowOut(BaseModel):
    kind: Literal["outdoor", "ventilate"]
    start: datetime
    end: datetime
    mean_pm2_5: float
    level: int

    @classmethod
    def of(cls, w: Window) -> "WindowOut":
        return cls(
            kind=w.kind.value,
            start=w.start,
            end=w.end,
            mean_pm2_5=round(w.mean_pm25, 1),
            level=w.level,
        )


class ChartPoint(BaseModel):
    time: datetime
    pm2_5: float | None
    level: int | None
    wind_speed_ms: float | None


class AirSummary(BaseModel):
    latitude: float
    longitude: float
    timezone: str
    current: CurrentAir
    headline: Headline
    windows: list[WindowOut]
    chart: list[ChartPoint]
    fetched_at: datetime
    stale: bool = False


class InsufficientDataError(ValueError):
    """The forecast doesn't cover `now` or lacks the history needed for current indices."""


# ------------------------------------------------------------------ current --


def _current_index(hours: Sequence[HourlyAir], now: datetime) -> int:
    for i in range(len(hours) - 1, -1, -1):
        if hours[i].time <= now:
            if now - hours[i].time >= HOUR:
                break  # forecast ends before now
            return i
    raise InsufficientDataError("forecast does not cover the current hour")


def _history(hours: Sequence[HourlyAir], idx: int, field: str, n: int) -> list[float | None]:
    """`n` values ending at `idx`, most recent first."""
    return [getattr(hours[j], field) if j >= 0 else None for j in range(idx, idx - n, -1)]


def _us_current(hours: Sequence[HourlyAir], idx: int) -> tuple[AqiValue, Pollutant, float | None]:
    nowcast_pm25 = aqi.nowcast(_history(hours, idx, "pm2_5", aqi.NOWCAST_HOURS))
    nowcast_pm10 = aqi.nowcast(_history(hours, idx, "pm10", aqi.NOWCAST_HOURS))
    hour = hours[idx]
    sub: dict[Pollutant, AqiValue] = {}
    if nowcast_pm25 is not None:
        sub[Pollutant.PM25] = aqi.us_aqi(Pollutant.PM25, nowcast_pm25)
    if nowcast_pm10 is not None:
        sub[Pollutant.PM10] = aqi.us_aqi(Pollutant.PM10, nowcast_pm10)
    for pollutant, value in (
        (Pollutant.O3, hour.us_aqi_o3),
        (Pollutant.NO2, hour.us_aqi_no2),
        (Pollutant.SO2, hour.us_aqi_so2),
        (Pollutant.CO, hour.us_aqi_co),
    ):
        if value is not None:
            sub[pollutant] = aqi.from_index(Scale.US, value)
    if not sub:
        raise InsufficientDataError("no pollutant data for the current hour")
    dominant = max(sub, key=lambda p: (sub[p].value, -_POLLUTANT_PRIORITY.index(p)))
    return sub[dominant], dominant, nowcast_pm25


def _eu_current(hour: HourlyAir) -> AqiValue | None:
    if hour.european_aqi is not None:
        return aqi.from_index(Scale.EU, hour.european_aqi)
    values = [
        aqi.eu_aqi(p, c)
        for p, c in (
            (Pollutant.PM25, hour.pm2_5),
            (Pollutant.PM10, hour.pm10),
            (Pollutant.NO2, hour.no2),
            (Pollutant.O3, hour.o3),
            (Pollutant.SO2, hour.so2),
        )
        if c is not None
    ]
    return max(values, key=lambda v: (v.level, v.value)) if values else None


def _naqi_current(hours: Sequence[HourlyAir], idx: int) -> AqiValue | None:
    """PM-based India NAQI from 24-hour means (CPCB needs >= 16 valid hours)."""
    values: list[AqiValue] = []
    for pollutant, field in ((Pollutant.PM25, "pm2_5"), (Pollutant.PM10, "pm10")):
        window = [v for v in _history(hours, idx, field, NAQI_WINDOW_H) if v is not None]
        if len(window) >= NAQI_MIN_VALID_H:
            values.append(aqi.naqi(pollutant, fmean(window)))
    return max(values, key=lambda v: (v.level, v.value)) if values else None


# ----------------------------------------------------------------- headline --


def _mean(values: Sequence[float | None]) -> float | None:
    valid = [v for v in values if v is not None]
    return fmean(valid) if valid else None


def _first_sustained(levels: Sequence[int | None], test: Callable[[int], bool]) -> int | None:
    """Index of the first run of HEADLINE_SUSTAIN_H hours that all satisfy `test`."""
    for i in range(len(levels) - HEADLINE_SUSTAIN_H + 1):
        span = levels[i : i + HEADLINE_SUSTAIN_H]
        if all(lv is not None and test(lv) for lv in span):
            return i
    return None


def build_headline(hours: Sequence[HourlyAir], idx: int, now_level: int) -> Headline:
    ahead = list(hours[idx + 1 : idx + 1 + HEADLINE_LOOKAHEAD_H])
    levels = [aqi.us_level_for_pm25(h.pm2_5) if h.pm2_5 is not None else None for h in ahead]
    recent_wind = _mean(_history(hours, idx, "wind_speed_ms", 3))

    better = _first_sustained(levels, lambda lv: lv < now_level)
    if better is not None:
        end_i = better
        while end_i < len(levels) and (lv := levels[end_i]) is not None and lv < now_level:
            end_i += 1
        start, end = ahead[better].time, ahead[end_i - 1].time + HOUR
        wind = _mean([h.wind_speed_ms for h in ahead[better : better + HEADLINE_SUSTAIN_H]])
        picks_up = (
            wind is not None
            and recent_wind is not None
            and wind >= WIND_PICKUP_MIN_MS
            and wind >= WIND_PICKUP_RATIO * recent_wind
        )
        kind = HeadlineKind.IMPROVING_WIND if picks_up else HeadlineKind.IMPROVING
        return Headline(kind=kind, level=now_level, start=start, end=end)

    worse = _first_sustained(levels, lambda lv: lv > now_level)
    if worse is not None:
        span = ahead[worse : worse + 3]
        wind = _mean([h.wind_speed_ms for h in span])
        blh = _mean([h.boundary_layer_m for h in span])
        stagnant = (
            wind is not None and wind < STAGNANT_WIND_MS and (blh is None or blh < STAGNANT_BLH_M)
        )
        kind = HeadlineKind.WORSENING_STAGNANT if stagnant else HeadlineKind.WORSENING
        return Headline(kind=kind, level=now_level, start=ahead[worse].time)

    return Headline(kind=HeadlineKind.STEADY, level=now_level)


# ------------------------------------------------------------------ summary --


def summarize(
    forecast: Forecast, now: datetime, *, fetched_at: datetime, stale: bool = False
) -> AirSummary:
    hours = forecast.hours
    idx = _current_index(hours, now)
    us, dominant, nowcast_pm25 = _us_current(hours, idx)
    eu = _eu_current(hours[idx])
    naqi = _naqi_current(hours, idx)
    hour = hours[idx]

    windows = [
        *best_outdoor_windows(hours, now, forecast.timezone),
        *best_ventilation_windows(hours, now, forecast.timezone),
    ]
    chart = [
        ChartPoint(
            time=h.time,
            pm2_5=h.pm2_5,
            level=aqi.us_level_for_pm25(h.pm2_5) if h.pm2_5 is not None else None,
            wind_speed_ms=h.wind_speed_ms,
        )
        for h in hours[idx : idx + CHART_HOURS]
    ]
    return AirSummary(
        latitude=forecast.latitude,
        longitude=forecast.longitude,
        timezone=forecast.timezone,
        current=CurrentAir(
            time=hour.time,
            us=IndexReading.of(us),
            eu=IndexReading.of(eu) if eu else None,
            naqi=IndexReading.of(naqi) if naqi else None,
            dominant=dominant,
            pm2_5=hour.pm2_5,
            pm2_5_nowcast=round(nowcast_pm25, 1) if nowcast_pm25 is not None else None,
            temperature_c=hour.temperature_c,
            wind_speed_ms=hour.wind_speed_ms,
        ),
        headline=build_headline(hours, idx, us.level),
        windows=[WindowOut.of(w) for w in sorted(windows, key=lambda w: (w.start, w.kind))],
        chart=chart,
        fetched_at=fetched_at,
        stale=stale,
    )


def air_drivers(forecast: Forecast, summary: AirSummary) -> dict[str, list[str]]:
    """Separate verified weather/pollutant facts from possible contributing pollution factors.

    Returns message keys under `drivers.verified.*` and `drivers.possible.*` so UI and AI
    never state unverified local emission sources as confirmed facts.
    """
    cur = summary.current
    hour = next((h for h in forecast.hours if h.time == cur.time), None)
    verified: list[str] = []
    possible: list[str] = []

    if cur.wind_speed_ms is not None:
        if cur.wind_speed_ms < STAGNANT_WIND_MS:
            verified.append("low_wind")
        elif cur.wind_speed_ms >= WIND_PICKUP_MIN_MS:
            verified.append("breezy")

    if hour and hour.boundary_layer_m is not None and hour.boundary_layer_m < STAGNANT_BLH_M:
        verified.append("shallow_inversion")

    if cur.pm2_5 is not None and cur.pm2_5 > 35.4:
        verified.append("high_pm25")

    if hour and hour.pm10 is not None and hour.pm2_5 is not None and hour.pm10 > 0:
        if hour.pm2_5 / hour.pm10 >= 0.55:
            possible.append("combustion_smoke")
        else:
            possible.append("coarse_dust")

    if cur.us.level >= 2:
        if cur.dominant in (Pollutant.PM25, Pollutant.NO2, Pollutant.CO):
            possible.append("traffic_heating")
        if cur.temperature_c is not None and cur.temperature_c < 18:
            possible.append("winter_heating_burning")
        if cur.dominant == Pollutant.O3:
            possible.append("sunlight_ozone")

    if not verified:
        verified.append("modelled_cams")
    if not possible and cur.us.level >= 1:
        possible.append("urban_mix")
    return {"verified": verified, "possible": possible}
