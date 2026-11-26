"""Find the best upcoming hours for outdoor time and for airing out the home.

Outdoor: for each day in the horizon, the contiguous block of waking hours with the lowest
mean outdoor PM2.5.

Ventilation: only when opening windows actually helps, i.e. outdoor PM2.5 is meaningfully
lower than the estimated indoor level of a closed home, and there is enough wind to
exchange air. Indoor level is estimated as the closed-home infiltration ratio times the
recent outdoor mean (a steady-state approximation; Phase 3's exposure model refines it).

The thresholds marked "heuristic" only decide *when* to suggest an action; they never
produce a number shown to the user.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import StrEnum
from itertools import pairwise
from statistics import fmean
from zoneinfo import ZoneInfo

from clearair.air.aqi_convert import us_level_for_pm25
from clearair.air.models import HourlyAir
from clearair.impact.factors import INFILTRATION_CLOSED_HOME

HOUR = timedelta(hours=1)

OUTDOOR_DURATION_H = 2
OUTDOOR_WAKING_HOURS = (7, 21)  # local clock: window must start at/after 07:00, end by 21:00
VENT_WAKING_HOURS = (6, 23)
VENT_MAX_DURATION_H = 3
# Heuristic: outdoor must be at least 20% below the estimated indoor level, so airing out
# clearly lowers indoor PM2.5 rather than just swapping like for like.
VENT_MARGIN = 0.8
# Heuristic: below ~1 m/s, opening windows exchanges little air.
VENT_MIN_WIND_MS = 1.0
# Heuristic: closed homes exchange their air roughly every 1-3 hours, so indoor levels
# track the outdoor mean of the last few hours.
INDOOR_LOOKBACK_H = 6


class WindowKind(StrEnum):
    OUTDOOR = "outdoor"
    VENTILATE = "ventilate"


@dataclass(frozen=True, slots=True)
class Window:
    kind: WindowKind
    start: datetime  # inclusive, UTC
    end: datetime  # exclusive, UTC
    mean_pm25: float
    level: int  # US AQI category level of the mean concentration

    @property
    def hours(self) -> int:
        return round((self.end - self.start) / HOUR)


def _upcoming(hours: Sequence[HourlyAir], now: datetime) -> list[HourlyAir]:
    """Hours whose slot hasn't ended yet (the current hour counts)."""
    return [h for h in hours if h.time + HOUR > now]


def _in_waking(h: HourlyAir, tz: ZoneInfo, waking: tuple[int, int], length: int = 1) -> bool:
    start = h.time.astimezone(tz)
    end_hour = start.hour + length
    return start.hour >= waking[0] and end_hour <= waking[1]


def _make(kind: WindowKind, block: Sequence[HourlyAir]) -> Window:
    mean = fmean(h.pm2_5 for h in block if h.pm2_5 is not None)
    return Window(kind, block[0].time, block[-1].time + HOUR, mean, us_level_for_pm25(mean))


def _contiguous(block: Sequence[HourlyAir]) -> bool:
    return all(b.time - a.time == HOUR for a, b in pairwise(block))


def best_outdoor_windows(
    hours: Sequence[HourlyAir],
    now: datetime,
    timezone: str,
    *,
    duration: int = OUTDOOR_DURATION_H,
    waking: tuple[int, int] = OUTDOOR_WAKING_HOURS,
    horizon_h: int = 48,
) -> list[Window]:
    """Lowest-PM2.5 block of `duration` waking hours for each local day in the horizon."""
    tz = ZoneInfo(timezone)
    upcoming = [h for h in _upcoming(hours, now) if h.time < now + timedelta(hours=horizon_h)]
    best: dict[date, Window] = {}
    for i in range(len(upcoming) - duration + 1):
        block = upcoming[i : i + duration]
        if (
            not _contiguous(block)
            or any(h.pm2_5 is None for h in block)
            or not _in_waking(block[0], tz, waking, duration)
        ):
            continue
        candidate = _make(WindowKind.OUTDOOR, block)
        day = block[0].time.astimezone(tz).date()
        if day not in best or candidate.mean_pm25 < best[day].mean_pm25:
            best[day] = candidate
    return sorted(best.values(), key=lambda w: w.start)


def _indoor_estimate(series: Sequence[HourlyAir], index: int, infiltration: float) -> float | None:
    previous = [
        h.pm2_5 for h in series[max(0, index - INDOOR_LOOKBACK_H) : index] if h.pm2_5 is not None
    ]
    return infiltration * fmean(previous) if previous else None


def best_ventilation_windows(
    hours: Sequence[HourlyAir],
    now: datetime,
    timezone: str,
    *,
    infiltration: float = INFILTRATION_CLOSED_HOME.value,
    margin: float = VENT_MARGIN,
    min_wind_ms: float = VENT_MIN_WIND_MS,
    waking: tuple[int, int] = VENT_WAKING_HOURS,
    max_duration: int = VENT_MAX_DURATION_H,
    horizon_h: int = 48,
) -> list[Window]:
    """Per local day, the cleanest run (up to `max_duration` h) when airing out clearly helps."""
    tz = ZoneInfo(timezone)
    series = list(hours)
    first = next((i for i, h in enumerate(series) if h.time + HOUR > now), len(series))
    limit = now + timedelta(hours=horizon_h)

    def qualifies(i: int) -> bool:
        h = series[i]
        if h.time >= limit or h.pm2_5 is None or not _in_waking(h, tz, waking):
            return False
        if h.wind_speed_ms is not None and h.wind_speed_ms < min_wind_ms:
            return False
        indoor = _indoor_estimate(series, i, infiltration)
        return indoor is not None and h.pm2_5 <= margin * indoor

    runs: list[list[HourlyAir]] = []
    current: list[HourlyAir] = []
    for i in range(first, len(series)):
        if qualifies(i) and (not current or series[i].time - current[-1].time == HOUR):
            current.append(series[i])
            continue
        if current:
            runs.append(current)
        current = [series[i]] if qualifies(i) else []
    if current:
        runs.append(current)

    best: dict[date, Window] = {}
    for run in runs:
        length = min(len(run), max_duration)
        candidates = [
            _make(WindowKind.VENTILATE, run[j : j + length]) for j in range(len(run) - length + 1)
        ]
        candidate = min(candidates, key=lambda w: w.mean_pm25)
        day = candidate.start.astimezone(tz).date()
        if day not in best or candidate.mean_pm25 < best[day].mean_pm25:
            best[day] = candidate
    return sorted(best.values(), key=lambda w: w.start)
