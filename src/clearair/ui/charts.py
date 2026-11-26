"""Server-side geometry for the 48-hour PM2.5 chart (no chart library, no JS required).

The marks (line, area wash, gridlines, window shading) are drawn in an SVG stretched to the
container (`preserveAspectRatio="none"`, non-scaling strokes). All text, plus the "now"
dot, is HTML positioned by percentage, so labels stay legible at phone widths instead of
shrinking with the SVG. A small script adds the crosshair tooltip; a table view carries
every value without it.
"""

import json
import math
from dataclasses import dataclass, field
from datetime import date
from zoneinfo import ZoneInfo

from clearair.air.aqi_convert import CATEGORIES, US_TABLES, Pollutant, Scale
from clearair.air.summary import AirSummary
from clearair.i18n.formatting import Formatter

VIEW_W = 1000.0
VIEW_H = 300.0
NICE_STEPS = (10, 20, 25, 50, 100, 150, 200, 250, 300, 400, 500, 750, 1000)


@dataclass(frozen=True, slots=True)
class YTick:
    top_pct: float
    value_label: str
    category_key: str  # i18n key aqi.us.<key> of the band that STARTS above this line
    level: int
    show_value: bool = True  # False when too close to the label below it


@dataclass(frozen=True, slots=True)
class XTick:
    left_pct: float
    label: str
    is_day: bool  # local midnight: draws a day separator and a day label
    minor: bool = False  # 6 AM / 6 PM: hidden on narrow screens to avoid collisions


# Value labels closer than this (as % of plot height) to the one below are skipped;
# their gridlines stay. Keeps "0" and "9" from overprinting when the peak is high.
MIN_Y_LABEL_GAP_PCT = 8.0


@dataclass(frozen=True, slots=True)
class Shade:
    left_pct: float
    width_pct: float
    kind: str
    label: str


@dataclass
class PmChart:
    line_d: str
    area_d: str
    y_max: float
    y_ticks: list[YTick]
    x_ticks: list[XTick]
    shades: list[Shade]
    now_left_pct: float
    now_top_pct: float
    now_label: str
    peak_left_pct: float | None
    peak_top_pct: float | None
    peak_label: str | None
    points_json: str
    rows: list[dict[str, str]] = field(default_factory=list)


def _nice_max(value: float) -> float:
    target = max(value * 1.1, 40.0)
    return float(next((s for s in NICE_STEPS if s >= target), math.ceil(target / 250) * 250))


def build_pm_chart(summary: AirSummary, fmt: Formatter) -> PmChart | None:
    # (chart index, concentration) for hours that have data.
    series: list[tuple[int, float]] = [
        (i, p.pm2_5) for i, p in enumerate(summary.chart) if p.pm2_5 is not None
    ]
    if len(series) < 2:
        return None
    tz = summary.timezone
    n = len(summary.chart)
    y_max = _nice_max(max(v for _, v in series))

    def x(i: int) -> float:
        return VIEW_W * i / (n - 1)

    def y(v: float) -> float:
        return VIEW_H * (1 - v / y_max)

    coords = [(x(i), y(v)) for i, v in series]
    line_d = "M" + " L".join(f"{cx:.1f},{cy:.1f}" for cx, cy in coords)
    area_d = f"{line_d} L{coords[-1][0]:.1f},{VIEW_H} L{coords[0][0]:.1f},{VIEW_H} Z"

    # Gridlines at the US AQI PM2.5 category boundaries that fall inside the plot.
    us_keys = CATEGORIES[Scale.US]
    y_ticks: list[YTick] = []
    last_label_pct = 100.0  # the "0" label at the baseline
    for level, seg in enumerate(US_TABLES[Pollutant.PM25][:-1]):
        if seg.c_hi >= y_max:
            break
        top = 100 * y(seg.c_hi) / VIEW_H
        show = last_label_pct - top >= MIN_Y_LABEL_GAP_PCT
        if show:
            last_label_pct = top
        y_ticks.append(
            YTick(
                top_pct=top,
                value_label=fmt.number(seg.c_hi),
                category_key=us_keys[level + 1],
                level=level + 1,
                show_value=show,
            )
        )

    zone = ZoneInfo(tz)
    today: date = summary.current.time.astimezone(zone).date()
    x_ticks: list[XTick] = []
    for i, p in enumerate(summary.chart):
        local = p.time.astimezone(zone)
        if i == 0 or local.hour % 6:
            continue
        is_day = local.hour == 0
        label = fmt.day(p.time, tz, today) if is_day else fmt.hour(p.time, tz)
        x_ticks.append(XTick(100 * x(i) / VIEW_W, label, is_day, minor=local.hour in (6, 18)))

    start, step = summary.chart[0].time, summary.chart[1].time - summary.chart[0].time
    shades: list[Shade] = []
    for w in summary.windows:
        i0 = (w.start - start) / step
        i1 = min((w.end - start) / step, n - 1)
        if i1 <= 0 or i0 >= n - 1:
            continue
        i0 = max(i0, 0)
        shades.append(
            Shade(
                left_pct=100 * i0 / (n - 1),
                width_pct=100 * (i1 - i0) / (n - 1),
                kind=w.kind,
                label=fmt.t(f"chart.window_{w.kind}"),
            )
        )

    now_i, now_value = series[0]
    peak_i, peak_value = max(series, key=lambda iv: iv[1])
    # Label the peak only when it's later and clearly higher than now (selective labels).
    show_peak = peak_i >= 3 and peak_value > now_value * 1.15

    tooltip_points = []
    rows = []
    for p in summary.chart:
        category = fmt.t(f"aqi.us.{CATEGORIES[Scale.US][p.level]}") if p.level is not None else ""
        when = f"{fmt.day(p.time, tz, today)} {fmt.hour(p.time, tz)}"
        value = fmt.number(p.pm2_5) if p.pm2_5 is not None else "–"  # noqa: RUF001 - en dash for "no data"
        tooltip_points.append({"t": when, "v": value, "c": category})
        rows.append({"time": when, "value": value, "category": category})

    return PmChart(
        line_d=line_d,
        area_d=area_d,
        y_max=y_max,
        y_ticks=y_ticks,
        x_ticks=x_ticks,
        shades=shades,
        now_left_pct=100 * x(now_i) / VIEW_W,
        now_top_pct=100 * y(now_value) / VIEW_H,
        now_label=fmt.number(now_value),
        peak_left_pct=100 * x(peak_i) / VIEW_W if show_peak else None,
        peak_top_pct=100 * y(peak_value) / VIEW_H if show_peak else None,
        peak_label=fmt.number(peak_value) if show_peak else None,
        points_json=json.dumps(tooltip_points, ensure_ascii=False),
        rows=rows,
    )
