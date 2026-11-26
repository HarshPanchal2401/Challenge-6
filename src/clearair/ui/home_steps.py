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

    steps: list[Step] = []
    closed_ratio = r["home_leaky"] if leaky else r["home_closed"]
    a, lv = _aqi(outdoor_pm25 * closed_ratio)
    steps.append(Step("home:close", "close", "app-window", _priority(out_level, 2), a, lv))
    if profile.home.window_sealing != "good":
        a, lv = _aqi(outdoor_pm25 * r["home_closed"])
        steps.append(Step("home:seal", "seal", "shield-check", _priority(out_level, 3), a, lv))
    steps.append(Step("home:smoke", "smoke", "flame", _priority(out_level, 2), None, None))
    a, lv = _aqi(outdoor_pm25 * r["home_purifier"])
    steps.append(Step("home:purifier", "purifier", "wind", _priority(out_level, 3), a, lv))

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
        out_aqi, out_level, start_aqi, start_level, steps, people, profile.has_sensitive_member
    )
