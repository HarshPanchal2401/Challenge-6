"""View-model for the Today page: short answers and the "cleanest air" bars, all from live data.

Every string is chosen in code from the forecast and the verified health bands; nothing here is
written by the AI.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from clearair.air.summary import AirSummary, WindowOut
from clearair.health import quick_answers as qa
from clearair.i18n import Translator
from clearair.i18n.formatting import Formatter
from clearair.impact.models import ImpactEstimate
from clearair.profile import Profile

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


@dataclass(frozen=True, slots=True)
class ChecklistItem:
    id: str
    title: str
    reason: str
    personal_benefit: str
    environmental_benefit: str | None
    evidence: str
    alternative: str
    impact_ref: str | None = None
    comparison: str | None = None


def outdoor_window_today(summary: AirSummary, now: datetime) -> WindowOut | None:
    """Find the remaining outdoor window for the forecast location's calendar day."""
    zone = ZoneInfo(summary.timezone)
    today = now.astimezone(zone).date()
    return next(
        (
            window
            for window in summary.windows
            if window.kind == "outdoor"
            and window.end > now
            and window.start.astimezone(zone).date() == today
        ),
        None,
    )


def build_checklist(
    summary: AirSummary,
    profile: Profile,
    impacts: Sequence[ImpactEstimate],
    t: Translator,
    fmt: Formatter,
    now: datetime,
) -> list[ChecklistItem]:
    """Build up to five daily actions grounded in the forecast, profile and estimates."""
    impact_ids = {estimate.id for estimate in impacts}
    level = summary.current.us.level
    tz = summary.timezone
    today = fmt.local_date(now, tz)
    outdoor = outdoor_window_today(summary, now)
    win_str = (
        f"{fmt.day(outdoor.start, tz, today)}, {fmt.hour_range(outdoor.start, outdoor.end, tz)}"
        if outdoor
        else t("today.no_window")
    )
    items: list[ChecklistItem] = []

    # 1. Outdoor activity / exercise timing
    if outdoor or level >= 2 or profile.lifestyle.outdoor_exercise != "none":
        exercise_ref = (
            "exercise_best_window"
            if outdoor and outdoor.level < 3 and "exercise_best_window" in impact_ids
            else None
        )
        outdoor_reason = (
            t("checklist.exercise.forecast", window=win_str, pm=fmt.number(outdoor.mean_pm2_5))
            if outdoor
            else t("checklist.exercise.no_window")
        )
        if outdoor and outdoor.level >= 2:
            outdoor_reason += " " + t("checklist.exercise.elevated")
        indoor_activity = (outdoor is not None and outdoor.level >= 3) or (
            outdoor is None and level >= 2
        )
        items.append(
            ChecklistItem(
                id=exercise_ref or "check:outdoor_window",
                title=t(
                    "checklist.exercise.indoors"
                    if indoor_activity
                    else "checklist.exercise.kids"
                    if profile.household.children
                    else "checklist.exercise.title"
                ),
                reason=outdoor_reason,
                personal_benefit=t("checklist.exercise.personal"),
                environmental_benefit=None,
                evidence=t("checklist.evidence_forecast", aqi=summary.current.us.display),
                alternative=t("checklist.exercise.alt"),
                impact_ref=exercise_ref,
            )
        )

    # 2. Kitchen exhaust / indoor smoke control
    items.append(
        ChecklistItem(
            id="check:kitchen_exhaust",
            title=t("checklist.exhaust.title")
            if profile.home.has_exhaust_fan
            else t("checklist.cook_vent.reduce_smoke"),
            reason=t(
                "checklist.exhaust.reason",
                fuel=t(f"options.cooking.{profile.home.cooking_fuel.value}"),
            ),
            personal_benefit=t("checklist.exhaust.personal"),
            environmental_benefit=None,
            evidence=t("checklist.evidence_indoor"),
            alternative=t("checklist.cook_vent.alt"),
        )
    )

    # 3. Commute / no idling / low-emission swap
    commute_est = next(
        (
            e
            for e in impacts
            if e.id.startswith("commute_")
            and e.co2e_avoided_kg is not None
            and e.co2e_avoided_kg.low > 0
            and (level < 3 or not e.id.endswith(("_to_walk", "_to_cycle")))
        ),
        None,
    )
    if commute_est is not None:
        to = commute_est.id.rsplit("_to_", 1)[1]
        to_name = t(f"fallback.name.{to}")
        items.append(
            ChecklistItem(
                id=commute_est.id,
                title=t("checklist.commute.title", to=to_name),
                reason=t(
                    "checklist.commute.reason", km=round(profile.lifestyle.commute_km_one_way)
                ),
                personal_benefit=t("checklist.commute.personal"),
                environmental_benefit=t("checklist.commute.env"),
                evidence=t("checklist.evidence_factors"),
                alternative=t("checklist.commute.alt"),
                impact_ref=commute_est.id,
                comparison=t(
                    "checklist.commute.comparison",
                    target=t(f"options.commute.{to}"),
                    current=t(f"options.commute.{profile.lifestyle.commute_mode.value}"),
                ),
            )
        )
    elif profile.lifestyle.commute_mode.value in {
        "car_petrol",
        "car_diesel",
        "car_cng",
        "two_wheeler",
        "auto_rickshaw",
    }:
        items.append(
            ChecklistItem(
                id="check:no_idle",
                title=t("checklist.no_idle.title"),
                reason=t("checklist.no_idle.reason"),
                personal_benefit=t("checklist.no_idle.personal"),
                environmental_benefit=t("checklist.no_idle.env"),
                evidence=t("checklist.evidence_factors"),
                alternative=t("checklist.no_idle.alt"),
            )
        )

    # 4. Mask / respirator or sealing / purifier
    if level >= 2 or profile.has_sensitive_member:
        ref = "respirator_outside" if "respirator_outside" in impact_ids and level >= 2 else None
        items.append(
            ChecklistItem(
                id=ref or "check:mask",
                title=t("checklist.mask.title"),
                reason=t("checklist.mask.reason", aqi=summary.current.us.display),
                personal_benefit=t("checklist.mask.personal"),
                environmental_benefit=None,
                evidence=t("checklist.evidence_osha"),
                alternative=t("checklist.mask.alt"),
                impact_ref=ref,
            )
        )

    # 5. Bedroom clean air / sealing
    if "purifier_bedroom" in impact_ids or profile.home.has_purifier:
        ref = "purifier_bedroom" if "purifier_bedroom" in impact_ids else "home:purifier"
        items.append(
            ChecklistItem(
                id=ref,
                title=t("checklist.purifier.title"),
                reason=t("checklist.purifier.reason"),
                personal_benefit=t("checklist.purifier.personal"),
                environmental_benefit=None,
                evidence=t("checklist.evidence_indoor"),
                alternative=t("checklist.purifier.alt"),
                impact_ref="purifier_bedroom" if "purifier_bedroom" in impact_ids else None,
            )
        )
    elif "seal_gaps" in impact_ids:
        items.append(
            ChecklistItem(
                id="seal_gaps",
                title=t("checklist.seal.title"),
                reason=t("checklist.seal.reason"),
                personal_benefit=t("checklist.seal.personal"),
                environmental_benefit=None,
                evidence=t("checklist.evidence_indoor"),
                alternative=t("checklist.seal.alt"),
                impact_ref="seal_gaps",
            )
        )

    disliked = set(profile.feedback_disliked)
    filtered = [it for it in items if it.id not in disliked]
    return (filtered or items)[:5]
