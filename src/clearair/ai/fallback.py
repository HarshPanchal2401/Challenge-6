"""Rule-based daily plan, indoor hacks and alternatives, in the same schemas as the AI output.

Used when the LLM is unavailable, rate-limited or returns invalid output, and as the
default under MOCK_AI. Everything is built from the forecast summary, the household profile,
the health bands and the pre-computed impact estimates; text comes from the message catalog
so it is translated. The only numbers that appear are ones in `summary`/`impacts`.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from zoneinfo import ZoneInfo

from clearair.ai.schemas import (
    Action,
    Alternatives,
    DailyPlan,
    Hack,
    HackTier,
    IndoorHacks,
    RiskLevel,
    Swap,
    SwapCategory,
    TimeBlock,
    WeeklySummaryOutput,
)
from clearair.air.aqi_convert import CATEGORIES, Scale
from clearair.air.summary import AirSummary
from clearair.health.aqi_bands import band as health_band
from clearair.health.sensitive_groups import personal_guidance
from clearair.i18n import Translator
from clearair.i18n.formatting import Formatter
from clearair.impact.models import ImpactEstimate
from clearair.impact.purifier import purifier_sizing
from clearair.impact.scenarios import baseline_routine
from clearair.impact.tracker import Totals, Week
from clearair.profile import Profile, ScheduledActivity

WAKE = 6.0
BEDTIME = 22.0
END_OF_DAY = 23.98
OUTDOOR_BLOCK_H = 1.0
RISK: tuple[RiskLevel, ...] = ("low", "low", "moderate", "high", "very_high", "very_high")
BANDED = frozenset({"morning", "commute", "exercise"})
BUSY = frozenset({"commute_out", "commute_back", "work"})  # nobody free to go out or air out


def _band(level: int) -> str:
    return "clean" if level <= 1 else "mid" if level == 2 else "bad"


def _hhmm(hours: float) -> str:
    minutes = min(round(hours * 60), 24 * 60 - 1)
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


@dataclass
class Seg:
    start: float
    end: float
    kind: str
    location: str  # indoor | outdoor | transit
    ref: str | None = None
    label: str | None = None
    reason: str | None = None
    alternative: str | None = None


def _insert(segs: list[Seg], new: Seg) -> list[Seg]:
    """Cut `new` into the timeline, splitting whatever it overlaps."""
    out: list[Seg] = []
    for s in segs:
        if s.end <= new.start or s.start >= new.end:
            out.append(s)
            continue
        if s.start < new.start:
            out.append(Seg(s.start, new.start, s.kind, s.location, s.ref, s.label, s.reason, s.alternative))
        if s.end > new.end:
            out.append(Seg(new.end, s.end, s.kind, s.location, s.ref, s.label, s.reason, s.alternative))
    out.append(new)
    return sorted(out, key=lambda s: s.start)


def _skeleton(profile: Profile) -> list[Seg]:
    r = baseline_routine(profile)
    start, end = r.day_start, r.day_end
    segs: list[Seg] = []
    if r.transit is not None and r.commute_hours > 0:
        leave = max(start - r.commute_hours, WAKE + 0.25)
        back = min(end + r.commute_hours, BEDTIME - 0.5)
        segs += [
            Seg(WAKE, leave, "morning", "indoor"),
            Seg(leave, start, "commute_out", "transit"),
            Seg(start, end, "work", "indoor"),
            Seg(end, back, "commute_back", "transit"),
            Seg(back, BEDTIME, "evening", "indoor"),
        ]
    else:
        segs += [
            Seg(WAKE, start, "morning", "indoor"),
            Seg(start, end, "work", "indoor"),
            Seg(end, BEDTIME, "evening", "indoor"),
        ]
    segs.append(Seg(BEDTIME, END_OF_DAY, "night", "indoor"))
    return [s for s in segs if s.end - s.start >= 0.25]


def _level(summary: AirSummary, day: date, start: float, end: float) -> int:
    """Worst US AQI level among forecast hours in [start, end) on `day` (else the current level)."""
    zone = ZoneInfo(summary.timezone)
    levels = []
    for p in summary.chart:
        local = p.time.astimezone(zone)
        if p.level is not None and local.date() == day and start <= local.hour + 0.5 < end:
            levels.append(p.level)
    return max(levels) if levels else summary.current.us.level


def _local_window(summary: AirSummary, kind: str, day: date) -> tuple[float, float] | None:
    zone = ZoneInfo(summary.timezone)
    for w in summary.windows:
        if w.kind != kind or w.end <= summary.current.time:
            continue
        a, b = w.start.astimezone(zone), w.end.astimezone(zone)
        if a.date() == day:
            return a.hour + a.minute / 60, b.hour + b.minute / 60
    return None


# --------------------------------------------------------------------- plan --


def _hhmm_to_hours(hhmm: str) -> float:
    h, m = hhmm.split(":")
    return int(h) + int(m) / 60


def _apply_custom_activities(
    segs: list[Seg],
    activities: Sequence[ScheduledActivity],
    summary: AirSummary,
    day: date,
    t: Translator,
) -> list[Seg]:
    """Overlay user-defined schedule items, rescheduling flexible outdoor items to cleaner hours."""
    outdoor_win = _local_window(summary, "outdoor", day)
    activity_loc = {
        "office_school": "indoor",
        "commute": "transit",
        "morning_walk": "outdoor",
        "exercise": "outdoor",
        "outdoor_sports": "outdoor",
        "shopping_errands": "outdoor",
    }
    fixed_spans: list[tuple[float, float]] = []
    for act in activities:
        start = max(WAKE, min(_hhmm_to_hours(act.preferred_time), END_OF_DAY - 0.5))
        dur = max(0.5, min(act.duration_min / 60, 12.0))
        end = min(start + dur, END_OF_DAY)
        loc = activity_loc[act.kind]
        pref_level = _level(summary, day, start, end)
        title = act.label or t(f"schedule.kind.{act.kind}")

        if not act.flexible:
            fixed_spans.append((start, end))
            reason = t("fallback.reason.fixed", time=_hhmm(start), level=pref_level)
            alt = t("fallback.alt.indoor_or_mask") if loc == "outdoor" and pref_level >= 2 else None
            segs = _insert(segs, Seg(start, end, f"custom_{act.kind}", loc, None, title, reason, alt))
            continue

        moved = False
        if loc == "outdoor" and outdoor_win is not None and pref_level >= 2:
            cand_start = outdoor_win[0]
            cand_end = min(cand_start + min(dur, OUTDOOR_BLOCK_H), END_OF_DAY)
            overlaps_fixed = any(a < cand_end and b > cand_start for a, b in fixed_spans)
            if not overlaps_fixed and abs(cand_start - start) >= 0.5:
                reason = t(
                    "fallback.reason.rescheduled",
                    from_time=_hhmm(start),
                    to_time=_hhmm(cand_start),
                )
                alt = t("fallback.alt.indoor_move")
                segs = _insert(
                    segs,
                    Seg(
                        cand_start,
                        cand_end,
                        "exercise" if act.kind in ("exercise", "outdoor_sports") else "outdoor",
                        loc,
                        "exercise_best_window" if act.kind in ("exercise", "outdoor_sports") else None,
                        title,
                        reason,
                        alt,
                    ),
                )
                moved = True

        if not moved:
            reason = t("fallback.reason.kept", time=_hhmm(start))
            alt = t("fallback.alt.indoor_move") if loc == "outdoor" and pref_level >= 3 else None
            segs = _insert(segs, Seg(start, end, f"custom_{act.kind}", loc, None, title, reason, alt))
    return segs


def fallback_plan(
    summary: AirSummary,
    profile: Profile,
    impacts: Sequence[ImpactEstimate],
    t: Translator,
    day: date | None = None,
) -> DailyPlan:
    zone = ZoneInfo(summary.timezone)
    day = day or summary.current.time.astimezone(zone).date()
    ids = {e.id for e in impacts}
    segs = _skeleton(profile)
    exercises = profile.lifestyle.outdoor_exercise != "none"

    for kind, window_kind, location in (
        ("exercise" if exercises else "outdoor", "outdoor", "outdoor"),
        ("ventilate", "ventilate", "indoor"),
    ):
        win = _local_window(summary, window_kind, day)
        if win is None:
            continue
        hours = OUTDOOR_BLOCK_H if window_kind == "outdoor" else win[1] - win[0]
        new = Seg(
            win[0],
            win[0] + hours,
            kind,
            location,
            "exercise_best_window" if kind == "exercise" else None,
            reason=t("fallback.reason.best_window") if window_kind == "outdoor" else t("fallback.reason.vent_window"),
        )
        if any(s.kind in BUSY and s.start < new.end and s.end > new.start for s in segs):
            continue
        segs = _insert(segs, new)

    if profile.lifestyle.activities:
        segs = _apply_custom_activities(segs, profile.lifestyle.activities, summary, day, t)

    blocks = [_block(s, summary, profile, ids, day, t) for s in segs if s.end - s.start >= 0.25]
    level = summary.current.us.level
    return DailyPlan(
        summary=t(
            f"fallback.summary.{_band(level)}", band=t(f"aqi.us.{CATEGORIES[Scale.US][level]}")
        ),
        time_blocks=blocks,
        top_three_actions=_actions(impacts, profile, level, t),
        health_notes=_health_notes(profile, level, t),
    )


def _block(
    s: Seg, summary: AirSummary, profile: Profile, ids: set[str], day: date, t: Translator
) -> TimeBlock:
    level = _level(summary, day, s.start, s.end)
    risk = RISK[max(level - (1 if s.location == "indoor" else 0), 0)]
    if s.kind.startswith("custom_"):
        base_kind = s.kind.removeprefix("custom_")
        advice_map = {
            "office_school": t("fallback.block.work.advice"),
            "commute": t(f"fallback.block.commute.advice_{_band(level)}"),
            "morning_walk": t(f"fallback.block.exercise.advice_{_band(level)}"),
            "exercise": t(f"fallback.block.exercise.advice_{_band(level)}"),
            "outdoor_sports": t(f"fallback.block.exercise.advice_{_band(level)}"),
            "shopping_errands": t("fallback.block.outdoor.advice"),
        }
        return TimeBlock(
            start=_hhmm(s.start),
            end=_hhmm(s.end),
            activity=s.label or t(f"schedule.kind.{base_kind}"),
            location=s.location,
            risk_level=risk,
            advice=advice_map.get(base_kind, t("fallback.block.outdoor.advice")),
            reason=s.reason,
            alternative=s.alternative,
            impact_ref=s.ref if s.ref in ids else None,
        )
    key = "commute" if s.kind.startswith("commute") else s.kind
    suffix = f"advice_{_band(level)}" if key in BANDED else "advice"
    lower, ref = None, s.ref if s.ref in ids else None
    if key == "commute":
        pick = next((i for i in sorted(ids) if i.startswith("commute_")), None)
        if pick:
            to = pick.rsplit("_to_", 1)[1]
            lower, ref = t("fallback.lower_commute", to=t(f"fallback.name.{to}")), pick
    elif key == "evening":
        pick = next((i for i in sorted(ids) if i.startswith("cooking_")), None)
        if pick:
            lower, ref = (
                t("fallback.lower_cooking", to=t(f"fallback.name.{pick.rsplit('_to_', 1)[1]}")),
                pick,
            )
    elif key == "night" and "purifier_bedroom" in ids:
        lower, ref = t("fallback.lower_night"), "purifier_bedroom"
    return TimeBlock(
        start=_hhmm(s.start),
        end=_hhmm(s.end),
        activity=s.label or t(f"fallback.block.{key}.title"),
        location=s.location,
        risk_level=risk,
        advice=t(f"fallback.block.{key}.{suffix}"),
        reason=s.reason or t(f"fallback.reason.{key}", default=t(f"fallback.block.{key}.{suffix}")),
        alternative=s.alternative,
        lower_emission_option=lower,
        impact_ref=ref,
    )


# impact-id prefix -> action copy key, in priority order
ACTION_KEY = {
    "respirator_outside": "respirator",
    "purifier_bedroom": "purifier",
    "exercise_best_window": "exercise",
    "car_recirculation": "car",
    "seal_gaps": "seal",
    "commute_": "commute",
    "cooking_": "cooking",
    "heating_": "heating",
    "stop_burning_": "stop_burning",
}
ACTION_ORDER = tuple(ACTION_KEY)


def action_for(est: ImpactEstimate, t: Translator) -> Action | None:
    """Plain-language title and detail for an impact estimate (None if it has no copy)."""
    kind = next((k for p, k in ACTION_KEY.items() if est.id.startswith(p)), None)
    if kind is None:
        return None
    params: dict[str, str] = {}
    if "_to_" in est.id:
        params["to"] = t(f"fallback.name.{est.id.rsplit('_to_', 1)[1]}")
    return Action(
        title=t(f"fallback.action.{kind}.title", **params),
        detail=t(f"fallback.action.{kind}.detail", **params),
        reason=t(f"fallback.action.{kind}.reason", **params),
        personal_benefit=t(f"fallback.action.{kind}.personal", **params),
        environmental_benefit=(
            t(f"fallback.action.{kind}.env", **params)
            if (est.co2e_avoided_kg or est.pm25_avoided_g)
            else None
        ),
        evidence=est.sources[0] if est.sources else None,
        alternative=t(f"fallback.action.{kind}.alt", **params),
        impact_ref=est.id,
    )


def _actions(
    impacts: Sequence[ImpactEstimate], profile: Profile, level: int, t: Translator
) -> list[Action]:
    disliked = set(profile.feedback_disliked)
    by_prefix: list[ImpactEstimate] = []
    for prefix in ACTION_ORDER:
        if prefix == "respirator_outside" and level < 3:
            continue  # masks matter when air is clearly unhealthy
        by_prefix += [
            e
            for e in impacts
            if e.id.startswith(prefix) and e not in by_prefix and e.id not in disliked
        ][:1]
    if not by_prefix:
        by_prefix = [e for e in impacts][:3]
    actions = [a for e in by_prefix[:3] if (a := action_for(e, t))]
    for generic in ("windows", "check_air"):
        if len(actions) < 3:
            actions.append(
                Action(
                    title=t(f"fallback.action.{generic}.title"),
                    detail=t(f"fallback.action.{generic}.detail"),
                    reason=t(f"fallback.action.{generic}.reason"),
                    personal_benefit=t(f"fallback.action.{generic}.personal"),
                    alternative=t(f"fallback.action.{generic}.alt"),
                )
            )
    return actions


def _health_notes(profile: Profile, level: int, t: Translator) -> list[str]:
    b = health_band(level)
    notes = [t(k) for k in (b.everyone,) if k]
    personal = personal_guidance(profile, level)
    if personal:
        notes.append(
            t(
                "health.personal",
                who=t(f"health.who.{personal.group.value}"),
                advice=t(personal.keys[0]),
            )
        )
        notes += [t(k) for k in personal.keys[1:]]
    elif b.sensitive and profile.has_sensitive_member:
        notes.append(t(b.sensitive))
    notes.append(t("fallback.emergency"))
    return notes[:6]


# -------------------------------------------------------------------- hacks --

# (id, tier, steps, impact ref, has caution)
HACKS: tuple[tuple[str, HackTier, int, str | None, bool], ...] = (
    ("seal_gaps", "free", 3, "seal_gaps", False),
    ("cooking_vent", "free", 3, None, False),
    ("avoid_smoke", "free", 3, None, True),
    ("air_out_smart", "free", 3, None, False),
    ("plants_myth", "free", 2, None, False),
    ("box_fan_filter", "low_cost", 4, "purifier_bedroom", False),
    ("weatherstrip", "low_cost", 3, "seal_gaps", False),
    ("respirator", "low_cost", 3, "respirator_outside", False),
    ("purifier", "investment", 4, "purifier_bedroom", False),
)


def fallback_hacks(
    profile: Profile, impacts: Sequence[ImpactEstimate], t: Translator
) -> IndoorHacks:
    ids = {e.id for e in impacts}
    size = purifier_sizing(profile.home.size_m2) if profile.home.size_m2 else None
    hacks = []
    for hid, tier, steps, ref, caution in HACKS:
        if hid == "purifier" and profile.home.has_purifier:
            continue
        if profile.prefer_low_cost and profile.lifestyle.budget == "tight" and tier == "investment":
            # Keep investment tab informative, or place free/low_cost first (already ordered).
            pass
        generic = "_generic" if hid == "purifier" and not size else ""
        params = (
            {"cadr": str(size.cadr_m3h), "cfm": str(size.cadr_cfm)}
            if size and hid == "purifier"
            else {}
        )
        hacks.append(
            Hack(
                title=t(f"fallback.hack.{hid}.title"),
                tier=tier,
                steps=[
                    t(
                        f"fallback.hack.{hid}.step{n}{generic if n == 2 else ''}",
                        **params,
                    )
                    for n in range(1, steps + 1)
                ],
                estimated_cost=t(f"fallback.hack.{hid}.cost"),
                reason=t(f"fallback.hack.{hid}.reason"),
                personal_benefit=t(f"fallback.hack.{hid}.benefit"),
                evidence=t(f"fallback.hack.{hid}.evidence"),
                alternative=t(f"fallback.hack.{hid}.alt"),
                impact_ref=ref if ref in ids else None,
                caution=t(f"fallback.hack.{hid}.caution") if caution else None,
            )
        )
    return IndoorHacks(hacks=hacks)


# ------------------------------------------------------------- alternatives --

SWAP_CATEGORY: tuple[tuple[str, SwapCategory], ...] = (
    ("commute_", "transport"),
    ("heating_", "heating"),
    ("cooking_", "cooking"),
    ("stop_burning_", "waste"),
)


def fallback_alternatives(
    profile: Profile, impacts: Sequence[ImpactEstimate], t: Translator
) -> Alternatives:
    swaps: list[Swap] = []
    disliked = set(profile.feedback_disliked)
    for est in impacts:
        if est.id in disliked:
            continue
        category = next((c for p, c in SWAP_CATEGORY if est.id.startswith(p)), None)
        if category is None:
            continue
        if est.id.startswith("stop_burning_"):
            kind = est.id.removeprefix("stop_burning_")
            current, alt = t(f"fallback.name.burn_{kind}"), t("fallback.name.no_burning")
        else:
            frm, to = est.id.split("_", 1)[1].split("_to_")
            current, alt = t(f"fallback.name.{frm}"), t(f"fallback.name.{to}")
        swaps.append(
            Swap(
                category=category,
                current=current,
                alternative=alt,
                feasibility_notes=t(f"fallback.swap.{category}.feasibility", to=alt),
                personal_benefit=t(f"fallback.swap.{category}.personal", to=alt),
                environmental_benefit=t(f"fallback.swap.{category}.env", to=alt),
                evidence=est.sources[0] if est.sources else None,
                alternative_option=t(f"fallback.swap.{category}.alt_opt"),
                impact_ref=est.id,
                first_step=t(f"fallback.swap.{category}.first_step", to=alt),
            )
        )
    if not swaps:
        swaps.append(
            Swap(
                category="energy",
                current=t("fallback.swap.generic.current"),
                alternative=t("fallback.swap.generic.alternative"),
                feasibility_notes=t("fallback.swap.generic.feasibility"),
                personal_benefit=t("fallback.swap.generic.personal"),
                environmental_benefit=t("fallback.swap.generic.env"),
                alternative_option=t("fallback.swap.generic.alt_opt"),
                first_step=t("fallback.swap.generic.first_step"),
            )
        )
    return Alternatives(swaps=swaps[:12])


def fallback_weekly_summary(
    week: Week,
    week_totals: Totals,
    history_days: list[dict[str, object]],
    t: Translator,
    fmt: Formatter,
) -> WeeklySummaryOutput:
    """Deterministic weekly summary when AI is off/busy or activity history is sparse."""
    total_done = sum(week.counts.values())
    if total_done == 0:
        return WeeklySummaryOutput(
            headline=t("weekly.empty_headline"),
            highlights=[t("weekly.empty_h1"), t("weekly.empty_h2")],
            next_week_tips=[t("weekly.tip_start"), t("weekly.tip_windows")],
            data_note=t("weekly.data_note"),
        )
    highlights = [
        t("weekly.h_actions", count=total_done, days=week.active_days),
        t("weekly.h_streak", streak=week.streak),
    ]
    if week_totals.co2e_kg and week_totals.co2e_kg.high > 0:
        highlights.append(
            t(
                "weekly.h_co2",
                low=fmt.number(max(week_totals.co2e_kg.low, 0.0), 1),
                high=fmt.number(week_totals.co2e_kg.high, 1),
            )
        )
    if week_totals.pm25_g and week_totals.pm25_g.high > 0:
        highlights.append(
            t(
                "weekly.h_pm25",
                low=fmt.number(max(week_totals.pm25_g.low, 0.0), 1),
                high=fmt.number(week_totals.pm25_g.high, 1),
            )
        )
    if history_days:
        avgs = [int(str(d.get("avg", 0))) for d in history_days if d.get("avg") is not None]
        if avgs:
            highlights.append(t("weekly.h_aqi", avg=round(sum(avgs) / len(avgs))))
    return WeeklySummaryOutput(
        headline=t("weekly.headline", count=total_done, days=week.active_days),
        highlights=highlights[:5],
        next_week_tips=[t("weekly.tip_windows"), t("weekly.tip_commute"), t("weekly.tip_indoor")],
        data_note=t("weekly.data_note"),
    )
