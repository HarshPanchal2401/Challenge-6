"""View-model for the Today page: short answers and the "cleanest air" bars, all from live data.

Every string is chosen in code from the forecast and the verified health bands; nothing here is
written by the AI.
"""

from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from clearair.air.summary import AirSummary, WindowOut
from clearair.health import quick_answers as qa
from clearair.i18n import Translator
from clearair.i18n.formatting import Formatter

BAR_HOURS = 18


@dataclass(frozen=True, slots=True)
class Quick:
    icon: str
    question: str
    answer: str


@dataclass(frozen=True, slots=True)
class Bar:
    level: int | None
    height: int  # percent of the chart height
    best: bool
    label: str  # accessible text: "6 PM: 82 µg/m³"


@dataclass(frozen=True, slots=True)
class TodayView:
    level: int
    best: str  # "Today, 4-6 PM" or a "no clean window" message
    quick: list[Quick]
    bars: list[Bar]
    ticks: list[str]  # four hour labels under the bars
    greeting: str  # "today.greeting.morning|afternoon|evening" (message key)


def _first_window(summary: AirSummary, kind: str, now: datetime) -> WindowOut | None:
    return next((w for w in summary.windows if w.kind == kind and w.end > now), None)


def build(
    summary: AirSummary, now: datetime, sensitive: bool, t: Translator, fmt: Formatter
) -> TodayView:
    tz = summary.timezone
    level = summary.current.us.level
    today = fmt.local_date(summary.current.time, tz)
    outdoor = _first_window(summary, "outdoor", now)
    when = (
        t(
            "today.when",
            day=fmt.day(outdoor.start, tz, today).capitalize(),
            range=fmt.hour_range(outdoor.start, outdoor.end, tz),
        )
        if outdoor
        else None
    )

    # Go outside?
    if level <= 1:
        outside = (
            t("today.outside.yes")
            if level == 0 or not outdoor
            else t("today.outside.best", when=when)
        )
    elif level == 2:
        outside = t("today.outside.best", when=when) if outdoor else t("today.outside.short")
    elif level == 3:
        outside = t("today.outside.short")
    else:
        outside = t("today.outside.avoid")

    # Open windows?
    vent = qa.safe_to_ventilate(summary, now)
    start, end = vent.params.get("start"), vent.params.get("end")
    if vent.answer == qa.Answer.YES:
        windows = t("today.windows.yes")
    elif isinstance(start, datetime) and isinstance(end, datetime):
        windows = t("today.windows.only", range=fmt.hour_range(start, end, tz))
    else:
        windows = t("today.windows.no")

    # Mask?
    mask = qa.mask_needed(level, sensitive)
    masks = {
        qa.Answer.YES: t("today.mask.yes"),
        qa.Answer.LIMITED: t("today.mask.sensitive"),
        qa.Answer.NO: t("today.mask.no"),
    }

    points = summary.chart[:BAR_HOURS]
    peak = max((p.pm2_5 or 0.0 for p in points), default=0.0) or 1.0
    unit = t("hero.unit_ugm3")
    bars = [
        Bar(
            level=p.level,
            height=max(8, round((p.pm2_5 or 0.0) / peak * 100)) if p.pm2_5 is not None else 4,
            best=bool(outdoor and outdoor.start <= p.time < outdoor.end),
            label=f"{fmt.hour(p.time, tz)}: "
            + (f"{fmt.number(p.pm2_5)} {unit}" if p.pm2_5 is not None else "-"),
        )
        for p in points
    ]
    step = max(1, len(points) // 3)
    ticks = [fmt.hour(p.time, tz) for p in points[::step]][:4]

    return TodayView(
        level=level,
        best=when or t("today.no_window"),
        quick=[
            Quick("sun", t("today.q.outside"), outside),
            Quick("app-window", t("today.q.windows"), windows),
            Quick("shield-check", t("today.q.mask"), masks[mask.answer]),
        ],
        bars=bars,
        ticks=ticks,
        greeting="today.greeting." + _part_of_day(now.astimezone(ZoneInfo(tz)).hour),
    )


def _part_of_day(hour: int) -> str:
    if 5 <= hour < 12:
        return "morning"
    return "afternoon" if 12 <= hour < 17 else "evening"
