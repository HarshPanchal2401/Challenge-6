"""Small SVG geometry helpers for templates: the AQI gauge and the health meter (semicircles)."""

import math
from dataclasses import dataclass

CX, CY, R = 100.0, 100.0, 80.0
AQI_TOPS = (50, 100, 150, 200, 300, 500)  # US AQI category tops; six equal 30° segments


def _pt(deg: float, r: float = R) -> tuple[float, float]:
    rad = math.radians(deg)
    return round(CX + r * math.cos(rad), 2), round(CY - r * math.sin(rad), 2)


def _arc(start_deg: float, end_deg: float, r: float = R) -> str:
    """SVG path for an arc drawn clockwise from start_deg down to end_deg (180 = left)."""
    (x1, y1), (x2, y2) = _pt(start_deg, r), _pt(end_deg, r)
    large = 1 if abs(start_deg - end_deg) > 180 else 0
    return f"M {x1} {y1} A {r} {r} 0 {large} 1 {x2} {y2}"


@dataclass(frozen=True, slots=True)
class Gauge:
    segments: list[tuple[int, str]]  # (level, path)
    needle: tuple[float, float]
    track: str = ""
    fill: str = ""


def aqi_gauge(value: int) -> Gauge:
    """Six coloured category segments, and a needle at `value` (log-ish, by category)."""
    segments = [(i, _arc(180 - i * 30 - 1.5, 180 - (i + 1) * 30 + 1.5)) for i in range(6)]
    low = 0
    position = 6.0
    for i, top in enumerate(AQI_TOPS):
        if value <= top:
            position = i + (value - low) / (top - low)
            break
        low = top
    return Gauge(segments, _pt(180 - min(position, 6.0) * 30, R - 22))


def meter(pct: float) -> Gauge:
    """A 0-100 % health meter: grey track and a filled arc up to `pct`."""
    pct = max(0.0, min(100.0, pct))
    end = 180 - pct * 1.8
    return Gauge([], _pt(end, R), track=_arc(180, 0), fill=_arc(180, end) if pct > 0.5 else "")
