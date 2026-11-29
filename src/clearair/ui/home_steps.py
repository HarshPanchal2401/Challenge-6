"""Home air, step by step: what the air inside could be after each step, and who needs what.

Indoor PM2.5 = outdoor PM2.5 x the published indoor/outdoor ratio for that situation
(`impact.factors.EXPOSURE_RATIOS`, central values), then converted to US AQI. These are
estimates for a typical home, shown as such. Nothing here is written by the AI.
"""

from dataclasses import dataclass

from clearair.air.aqi_convert import Pollutant, us_aqi
from clearair.impact.factors import EXPOSURE_RATIOS
from clearair.profile import Profile

Priority = str  # "now" | "today" | "optional"


@dataclass(frozen=True, slots=True)
class Step:
    id: str  # log id, e.g. "home:close"
    key: str  # message key under home_steps.*
    icon: str
    priority: Priority
    aqi_after: int | None  # None: prevents spikes rather than lowering the level
    level_after: int | None
    reason_key: str = ""
    benefit_key: str = ""
    cost_key: str = "free"


@dataclass(frozen=True, slots=True)
class Person:
    group: str  # "elderly" | "children" | "adults"
    icon: str
    bucket: str  # "low" | "mid" | "high"


@dataclass(frozen=True, slots=True)
class HomePlan:
    outdoor_aqi: int
    outdoor_level: int
    start_aqi: int  # windows open
    start_level: int
    steps: list[Step]
    people: list[Person]
    sensitive: bool
    has_purifier: bool = False
    has_exhaust_fan: bool = False
    ventilation_habit: str = "closed"
    budget: str = "moderate"


def _aqi(pm: float) -> tuple[int, int]:
    v = us_aqi(Pollutant.PM25, max(0.0, pm))
    return v.value, v.level


def _priority(level: int, urgent_from: int) -> Priority:
    if level >= urgent_from:
        return "now"
    return "today" if level >= urgent_from - 1 else "optional"


def build(outdoor_pm25: float, profile: Profile) -> HomePlan:
    r = {
        k: EXPOSURE_RATIOS[k].value
        for k in ("home_open", "home_leaky", "home_closed", "home_purifier")
    }
    out_aqi, out_level = _aqi(outdoor_pm25)
    start_aqi, start_level = _aqi(outdoor_pm25 * r["home_open"])
    leaky = profile.home.window_sealing == "poor" or profile.home.home_type == "informal"
    vent_open = profile.home.ventilation_habit == "often_open"

    steps: list[Step] = []
    closed_ratio = r["home_leaky"] if leaky else r["home_closed"]
    a, lv = _aqi(outdoor_pm25 * closed_ratio)
    close_prio = "now" if (vent_open and out_level >= 2) else _priority(out_level, 2)
    steps.append(
        Step(
            "home:close",
            "close",
            "app-window",
            close_prio,
            a,
            lv,
            reason_key="home_steps.close.reason_open" if vent_open else "home_steps.close.reason",
            benefit_key="home_steps.close.benefit",
            cost_key="free",
        )
    )
    if profile.home.window_sealing != "good":
        a, lv = _aqi(outdoor_pm25 * r["home_closed"])
        steps.append(
            Step(
                "home:seal",
                "seal",
                "shield-check",
                _priority(out_level, 3),
                a,
                lv,
                reason_key="home_steps.seal.reason",
                benefit_key="home_steps.seal.benefit",
                cost_key="free",
            )
        )
    smoke_reason = (
        "home_steps.smoke.reason_exhaust"
        if profile.home.has_exhaust_fan
        else "home_steps.smoke.reason_no_exhaust"
    )
    steps.append(
        Step(
            "home:smoke",
            "smoke",
            "flame",
            _priority(out_level, 2),
            None,
            None,
            reason_key=smoke_reason,
            benefit_key="home_steps.smoke.benefit",
            cost_key="free",
        )
    )
    a, lv = _aqi(outdoor_pm25 * r["home_purifier"])
    purifier_cost = (
        "free"
        if profile.home.has_purifier
        else "low_cost"
        if profile.lifestyle.budget == "tight"
        else "investment"
    )
    purifier_reason = (
        "home_steps.purifier.reason_own"
        if profile.home.has_purifier
        else "home_steps.purifier.reason"
    )
    steps.append(
        Step(
            "home:purifier",
            "purifier",
            "wind",
            "now" if (profile.home.has_purifier and out_level >= 2) else _priority(out_level, 3),
            a,
            lv,
            reason_key=purifier_reason,
            benefit_key="home_steps.purifier.benefit",
            cost_key=purifier_cost,
        )
    )

    bucket = "low" if out_level <= 1 else "mid" if out_level == 2 else "high"
    h = profile.household
    people = [
        Person(group, icon, bucket)
        for group, icon, n in (
            ("elderly", "heart", h.elderly),
            ("children", "school", h.children),
            ("adults", "users", h.adults),
        )
        if n > 0
    ]
    return HomePlan(
        out_aqi,
        out_level,
        start_aqi,
        start_level,
        steps,
        people,
        profile.has_sensitive_member,
        has_purifier=profile.home.has_purifier,
        has_exhaust_fan=profile.home.has_exhaust_fan,
        ventilation_habit=profile.home.ventilation_habit,
        budget=profile.lifestyle.budget,
    )
