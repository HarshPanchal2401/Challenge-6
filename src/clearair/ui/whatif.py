"""'What if I took the metro instead of driving?' Numbers from the impact engine, per commute day.

The page multiplies by the days a week the user picks (in the browser), so the arithmetic is
simple and visible; the per-day figures themselves come from `commute_switch`.
"""

from dataclasses import dataclass, replace

from clearair.impact.scenarios import Context, commute_switch
from clearair.profile import CommuteMode, Lifestyle

MOTOR_MODES = frozenset(
    {
        CommuteMode.CAR_PETROL,
        CommuteMode.CAR_DIESEL,
        CommuteMode.CAR_CNG,
        CommuteMode.TWO_WHEELER,
        CommuteMode.AUTO_RICKSHAW,
    }
)
EXAMPLE_MODE = CommuteMode.CAR_PETROL
EXAMPLE_KM = 12.0


@dataclass(frozen=True, slots=True)
class WhatIf:
    mode: str
    km_one_way: float
    example: bool  # True when the household has no motor commute saved
    co2_low_day: float  # kg CO2e avoided per commute day
    co2_high_day: float
    km_day: float  # km not driven per commute day
    start_days: int
    money_low_day: float = 0.0
    money_high_day: float = 0.0
    currency: str = "USD"


def build(ctx: Context) -> WhatIf | None:
    life = ctx.profile.lifestyle
    example = life.commute_mode not in MOTOR_MODES or life.commute_km_one_way <= 0
    mode = EXAMPLE_MODE if example else life.commute_mode
    km = EXAMPLE_KM if example else life.commute_km_one_way
    one_day = Lifestyle.model_validate(
        {
            **life.model_dump(),
            "commute_mode": mode,
            "commute_km_one_way": km,
            "commute_days_per_week": 1,
        }
    )
    est = commute_switch(
        replace(ctx, profile=ctx.profile.model_copy(update={"lifestyle": one_day})), "metro"
    )
    if est.co2e_avoided_kg is None:
        return None
    amt = est.cost_delta.amount if est.cost_delta else None
    cur = (est.cost_delta.currency if est.cost_delta and est.cost_delta.currency else "USD")
    return WhatIf(
        mode=mode.value,
        km_one_way=km,
        example=example,
        co2_low_day=est.co2e_avoided_kg.low,
        co2_high_day=est.co2e_avoided_kg.high,
        km_day=2 * km,
        start_days=3,
        money_low_day=amt.low if amt else 0.0,
        money_high_day=amt.high if amt else 0.0,
        currency=cur,
    )
