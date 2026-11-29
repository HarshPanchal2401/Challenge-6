"""Impact scenarios: realistic changes for a household, each evaluated into an ImpactEstimate.

A scenario compares the household's typical day (built from its profile) with the same day
after one change, using the exposure model and the emission calculators. Every estimate has a
stable id (the only thing the LLM may reference), translatable assumptions, and the sources
behind it. Scenarios that don't apply to the household return None.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from clearair.air.models import Forecast
from clearair.air.summary import AirSummary
from clearair.impact import emissions as em
from clearair.impact.emissions import Emission, Tri
from clearair.impact.exposure import Block, Micro, outdoor_lookup, reduction_pct
from clearair.impact.financial import commute_cost_delta
from clearair.impact.factors import (
    COOKING_EFFICIENCY,
    EXPOSURE_RATIOS,
    FUELS,
    HEATER_KW_PER_ROOM,
    HEATING_EFFICIENCY,
    HEATING_HOURS_PER_DAY,
    HEATING_SEASON_DAYS,
    KITCHEN_PM25,
    RESPIRATOR_LEAKAGE,
    TRAVEL_SPEED_KMH,
    Factor,
    grid_intensity,
    times,
)
from clearair.impact.models import (
    Assumption,
    Confidence,
    CostDelta,
    ImpactEstimate,
    Period,
    Quantity,
    Range,
)
from clearair.profile import CookingFuel, HeatingFuel, Profile

RATIOS: Mapping[Micro, Factor] = {Micro(k): v for k, v in EXPOSURE_RATIOS.items()}

PRIVATE_MODES = frozenset(
    {"two_wheeler", "auto_rickshaw", "car_petrol", "car_diesel", "car_cng", "car_ev"}
)
CAR_MODES = frozenset({"car_petrol", "car_diesel", "car_cng", "car_ev"})
TRANSIT_MICRO: dict[str, Micro] = {
    "walk": Micro.ROADSIDE,
    "cycle": Micro.CYCLE,
    "bus": Micro.BUS,
    "metro": Micro.METRO,
    "two_wheeler": Micro.TWO_WHEELER,
    "auto_rickshaw": Micro.TWO_WHEELER,
    # Baseline assumption: driving with outside air / windows open (common in older cars).
    "car_petrol": Micro.CAR_OPEN,
    "car_diesel": Micro.CAR_OPEN,
    "car_cng": Micro.CAR_OPEN,
    "car_ev": Micro.CAR_OPEN,
}
OUTSIDE_MICROS = frozenset(
    {
        Micro.OUTDOOR,
        Micro.ROADSIDE,
        Micro.CYCLE,
        Micro.BUS,
        Micro.TWO_WHEELER,
        Micro.CAR_OPEN,
        Micro.METRO,
    }
)
EXERCISE_HOUR = {"morning": 7.0, "afternoon": 16.0, "evening": 18.0}
NIGHT = (22.0, 6.0)  # bedroom hours for the purifier scenario
MIN_MEANINGFUL_PCT = 1.0  # don't suggest changes whose best case is below this


# ------------------------------------------------------------------ context --


@dataclass(frozen=True)
class Context:
    profile: Profile
    forecast: Forecast
    summary: AirSummary
    country_code: str | None
    day: date  # local date being planned

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.forecast.timezone)

    @property
    def outdoor_at(self) -> Callable[[datetime], float | None]:
        return outdoor_lookup({h.time: h.pm2_5 for h in self.forecast.hours})


def context_for(
    profile: Profile,
    forecast: Forecast,
    summary: AirSummary,
    country_code: str | None,
    day: date | None = None,
) -> Context:
    local_today = summary.current.time.astimezone(ZoneInfo(forecast.timezone)).date()
    return Context(profile, forecast, summary, country_code, day or local_today)


# ------------------------------------------------------------------ routine --

Segment = tuple[float, float, Micro]  # local clock hours [start, end)


@dataclass(frozen=True)
class Routine:
    """A typical day. Hours are local clock time, 0-24."""

    home: Micro
    night: Micro
    transit: Micro | None
    commute_hours: float
    day_start: float
    day_end: float
    exercise_at: float | None

    def segments(self) -> list[Segment]:
        segs: list[Segment] = [(0.0, 24.0, self.home)]
        segs = _overlay(segs, NIGHT[0], 24.0, self.night)
        segs = _overlay(segs, 0.0, NIGHT[1], self.night)
        if self.transit is not None and self.commute_hours > 0:
            leave = max(self.day_start - self.commute_hours, 0.0)
            back = min(self.day_end + self.commute_hours, 24.0)
            segs = _overlay(segs, leave, self.day_start, self.transit)
            segs = _overlay(segs, self.day_start, self.day_end, Micro.HOME_CLOSED)  # work/school
            segs = _overlay(segs, self.day_end, back, self.transit)
        if self.exercise_at is not None:
            segs = _overlay(segs, self.exercise_at, min(self.exercise_at + 1, 24.0), Micro.OUTDOOR)
        return segs

    def blocks(self, day: date, tz: ZoneInfo) -> list[Block]:
        midnight = datetime.combine(day, time(0), tz)
        return [
            Block(midnight + timedelta(hours=a), midnight + timedelta(hours=b), micro)
            for a, b, micro in self.segments()
            if b > a
        ]


def _overlay(segs: list[Segment], start: float, end: float, micro: Micro) -> list[Segment]:
    if end <= start:
        return segs
    out: list[Segment] = []
    for a, b, m in segs:
        if b <= start or a >= end:
            out.append((a, b, m))
            continue
        if a < start:
            out.append((a, start, m))
        if b > end:
            out.append((end, b, m))
    out.append((start, end, micro))
    return sorted(out)


def _hours(hhmm: str) -> float:
    h, m = hhmm.split(":")
    return int(h) + int(m) / 60


def _home_micro(profile: Profile) -> Micro:
    home = profile.home
    return (
        Micro.HOME_LEAKY
        if home.window_sealing == "poor" or home.home_type == "informal"
        else Micro.HOME_CLOSED
    )


def commute_hours(mode: str, km: float) -> float:
    return km / TRAVEL_SPEED_KMH[mode] if km > 0 and mode in TRAVEL_SPEED_KMH else 0.0


def baseline_routine(profile: Profile) -> Routine:
    life = profile.lifestyle
    mode = life.commute_mode.value
    commuting = mode != "none" and life.commute_days_per_week > 0 and life.commute_km_one_way > 0
    home = _home_micro(profile)
    return Routine(
        home=home,
        night=Micro.HOME_PURIFIER if profile.home.has_purifier else home,
        transit=TRANSIT_MICRO[mode] if commuting else None,
        commute_hours=commute_hours(mode, life.commute_km_one_way) if commuting else 0.0,
        day_start=_hours(life.day_start),
        day_end=_hours(life.day_end),
        exercise_at=EXERCISE_HOUR[life.exercise_time] if life.outdoor_exercise != "none" else None,
    )


# ------------------------------------------------------------------ helpers --


def _routine_assumptions(ctx: Context, routine: Routine) -> list[Assumption]:
    life = ctx.profile.lifestyle
    out = [Assumption(key="forecast_day", params={"day": ctx.day.isoformat()})]
    if routine.transit is not None:
        mode = life.commute_mode.value
        out.append(
            Assumption(
                key="commute",
                params={
                    "km": round(life.commute_km_one_way, 1),
                    "days": life.commute_days_per_week,
                    "mode": mode,
                },
            )
        )
        out.append(
            Assumption(key="travel_speed", params={"speed": TRAVEL_SPEED_KMH[mode], "mode": mode})
        )
    out.append(Assumption(key=f"home_{_home_micro(ctx.profile).value}"))
    return out


def _exposure_change(
    ctx: Context,
    current: Routine,
    suggested: Routine,
    suggested_ratios: Mapping[Micro, Factor] | None = None,
) -> Range | None:
    tz = ctx.tz
    return reduction_pct(
        current.blocks(ctx.day, tz),
        suggested.blocks(ctx.day, tz),
        ctx.outdoor_at,
        RATIOS,
        suggested_ratios,
    )


def _meaningful(r: Range | None) -> bool:
    return r is not None and r.high >= MIN_MEANINGFUL_PCT


def _estimate(
    id: str,
    *,
    confidence: Confidence,
    assumptions: list[Assumption],
    sources: list[str],
    exposure: Range | None = None,
    avoided: Emission | None = None,
    period: Period = "day",
    cost: CostDelta | None = None,
) -> ImpactEstimate:
    return ImpactEstimate(
        id=id,
        exposure_reduction_pct=exposure,
        co2e_avoided_kg=avoided.co2e_kg.range() if avoided and avoided.co2e_kg else None,
        pm25_avoided_g=avoided.pm25_g.range(1) if avoided and avoided.pm25_g else None,
        cost_delta=cost,
        period=period,
        confidence=confidence,
        assumptions=assumptions,
        sources=list(dict.fromkeys([*sources, *(avoided.sources if avoided else ())])),
    )


def _ratio_sources(*micros: Micro) -> list[str]:
    return [RATIOS[m].source for m in micros]


# -------------------------------------------------------- exposure scenarios --


def exercise_in_best_window(ctx: Context) -> ImpactEstimate | None:
    current = baseline_routine(ctx.profile)
    if current.exercise_at is None:
        return None
    tz = ctx.tz
    windows = [
        w
        for w in ctx.summary.windows
        if w.kind == "outdoor" and w.start.astimezone(tz).date() == ctx.day
    ]
    if not windows:
        return None
    best = windows[0].start.astimezone(tz)
    suggested = replace(current, exercise_at=best.hour + best.minute / 60)
    change = _exposure_change(ctx, current, suggested)
    if not _meaningful(change):
        return None
    return _estimate(
        "exercise_best_window",
        exposure=change,
        confidence="medium",
        assumptions=[
            *_routine_assumptions(ctx, current),
            Assumption(key="exercise", params={"time": ctx.profile.lifestyle.exercise_time}),
            Assumption(key="exercise_moved", params={"start": best.strftime("%H:%M")}),
        ],
        sources=_ratio_sources(Micro.OUTDOOR, current.home),
    )


def purifier_in_bedroom(ctx: Context) -> ImpactEstimate | None:
    if ctx.profile.home.has_purifier:
        return None
    current = baseline_routine(ctx.profile)
    suggested = replace(current, night=Micro.HOME_PURIFIER)
    change = _exposure_change(ctx, current, suggested)
    if not _meaningful(change):
        return None
    return _estimate(
        "purifier_bedroom",
        exposure=change,
        confidence="medium",
        assumptions=[
            *_routine_assumptions(ctx, current),
            Assumption(key="purifier_night"),
            Assumption(key="purifier_real_world"),
        ],
        sources=_ratio_sources(Micro.HOME_PURIFIER, current.home),
    )


def respirator_outside(ctx: Context) -> ImpactEstimate | None:
    routine = baseline_routine(ctx.profile)
    outside_hours = sum(b - a for a, b, m in routine.segments() if m in OUTSIDE_MICROS)
    if outside_hours <= 0:
        return None
    masked = {
        m: (times(r, RESPIRATOR_LEAKAGE, r.unit, "Worn outside") if m in OUTSIDE_MICROS else r)
        for m, r in RATIOS.items()
    }
    change = _exposure_change(ctx, routine, routine, suggested_ratios=masked)
    if not _meaningful(change):
        return None
    return _estimate(
        "respirator_outside",
        exposure=change,
        confidence="medium",
        assumptions=[
            *_routine_assumptions(ctx, routine),
            Assumption(key="respirator_hours", params={"hours": round(outside_hours, 1)}),
            Assumption(key="respirator_fit"),
        ],
        sources=[RESPIRATOR_LEAKAGE.source],
    )


def car_recirculation(ctx: Context) -> ImpactEstimate | None:
    current = baseline_routine(ctx.profile)
    if current.transit is not Micro.CAR_OPEN:
        return None
    change = _exposure_change(ctx, current, replace(current, transit=Micro.CAR_CLOSED))
    if not _meaningful(change):
        return None
    return _estimate(
        "car_recirculation",
        exposure=change,
        confidence="medium",
        assumptions=[*_routine_assumptions(ctx, current), Assumption(key="car_baseline_open")],
        sources=_ratio_sources(Micro.CAR_OPEN, Micro.CAR_CLOSED),
    )


def seal_home(ctx: Context) -> ImpactEstimate | None:
    current = baseline_routine(ctx.profile)
    if current.home is not Micro.HOME_LEAKY:
        return None
    suggested = replace(
        current,
        home=Micro.HOME_CLOSED,
        night=Micro.HOME_PURIFIER if current.night is Micro.HOME_PURIFIER else Micro.HOME_CLOSED,
    )
    change = _exposure_change(ctx, current, suggested)
    if not _meaningful(change):
        return None
    return _estimate(
        "seal_gaps",
        exposure=change,
        confidence="low",
        assumptions=[*_routine_assumptions(ctx, current), Assumption(key="sealing_effect")],
        sources=_ratio_sources(Micro.HOME_LEAKY, Micro.HOME_CLOSED),
    )


# ---------------------------------------------------------- commute switches --


def commute_options(profile: Profile) -> list[str]:
    """Realistic alternatives by distance (never assumes a car or a new purchase)."""
    life = profile.lifestyle
    km, mode = life.commute_km_one_way, life.commute_mode.value
    if mode == "none" or km <= 0 or life.commute_days_per_week == 0:
        return []
    options = []
    if km <= 3:
        options.append("walk")
    if km <= 8:
        options.append("cycle")
    if km >= 2:
        options += ["bus", "metro"]
    return [o for o in options if o != mode]


def commute_switch(ctx: Context, to_mode: str) -> ImpactEstimate:
    life = ctx.profile.lifestyle
    mode, km, days = life.commute_mode.value, life.commute_km_one_way, life.commute_days_per_week
    current = baseline_routine(ctx.profile)
    suggested = replace(
        current, transit=TRANSIT_MICRO[to_mode], commute_hours=commute_hours(to_mode, km)
    )
    weekly_km = 2 * km * days
    avoided = em.travel(mode, weekly_km, ctx.country_code) - em.travel(
        to_mode, weekly_km, ctx.country_code
    )
    quantities = []
    if mode in PRIVATE_MODES:
        quantities.append(Quantity(amount=Range.of(weekly_km, weekly_km, 0), unit="km_driven"))
    money = commute_cost_delta(mode, to_mode, weekly_km, ctx.country_code)
    assumptions = [*_routine_assumptions(ctx, current)]
    assumptions.append(
        Assumption(key="travel_speed", params={"speed": TRAVEL_SPEED_KMH[to_mode], "mode": to_mode})
    )
    if mode in PRIVATE_MODES:
        assumptions.append(Assumption(key="travel_alone"))
    if "metro" in (mode, to_mode) or mode == "car_ev" or to_mode == "car_ev":
        assumptions.append(Assumption(key="grid", params={"country": ctx.country_code or "world"}))
    if to_mode in ("walk", "cycle") and ctx.summary.current.us.level >= 3:
        assumptions.append(Assumption(key="severe_active_commute"))
    if money is not None:
        assumptions.append(Assumption(key="commute_cost", params={"currency": money[1]}))
    cost = (
        CostDelta(
            period="week",
            quantities=quantities,
            amount=money[0] if money else None,
            currency=money[1] if money else None,
        )
        if quantities or money
        else None
    )
    return _estimate(
        f"commute_{mode}_to_{to_mode}",
        exposure=_exposure_change(ctx, current, suggested),
        avoided=avoided,
        period="week",
        cost=cost,
        confidence="medium",
        assumptions=assumptions,
        sources=_ratio_sources(TRANSIT_MICRO[mode], TRANSIT_MICRO[to_mode]),
    )


# ---------------------------------------------------------- heating switches --

COMBUSTION_HEATING = frozenset(
    {HeatingFuel.COAL, HeatingFuel.WOOD, HeatingFuel.KEROSENE, HeatingFuel.LPG, HeatingFuel.GAS}
)


def heating_options(profile: Profile) -> list[str]:
    fuel = profile.home.heating_fuel
    if fuel not in COMBUSTION_HEATING or profile.home.heated_rooms == 0:
        return []
    options = ["electric"]
    if profile.lifestyle.budget != "tight":
        options.append("heat_pump")
    if fuel in (HeatingFuel.COAL, HeatingFuel.WOOD):
        options.append("lpg")
    return options


def heating_demand_kwh_per_day(profile: Profile) -> Tri:
    """Assumed daily heat demand (a stated input, not an uncertainty range)."""
    rooms = profile.home.heated_rooms
    return Tri.point(HEATER_KW_PER_ROOM.value * HEATING_HOURS_PER_DAY.value * rooms)


def heating_switch(ctx: Context, to_fuel: str) -> ImpactEstimate:
    fuel = ctx.profile.home.heating_fuel.value
    useful_season = heating_demand_kwh_per_day(ctx.profile) * HEATING_SEASON_DAYS
    avoided = em.heating(fuel, useful_season, ctx.country_code) - em.heating(
        to_fuel, useful_season, ctx.country_code
    )
    quantities = [
        Quantity(
            amount=em.fuel_mass_kg(fuel, em.energy_input(useful_season, _heat_eff(fuel))).range(0),
            unit=f"kg_{fuel}",
        )
    ]
    if to_fuel in em.ELECTRIC:
        quantities.append(
            Quantity(
                amount=(em.energy_input(useful_season, _heat_eff(to_fuel)) * -1).range(0),
                unit="kwh_electricity",
            )
        )
    elif to_fuel in FUELS:
        quantities.append(
            Quantity(
                amount=(
                    em.fuel_mass_kg(to_fuel, em.energy_input(useful_season, _heat_eff(to_fuel)))
                    * -1
                ).range(0),
                unit=f"kg_{to_fuel}",
            )
        )
    return _estimate(
        f"heating_{fuel}_to_{to_fuel}",
        avoided=avoided,
        period="season",
        cost=CostDelta(period="season", quantities=quantities),
        confidence="low",
        assumptions=[
            Assumption(
                key="heating_demand",
                params={
                    "rooms": ctx.profile.home.heated_rooms,
                    "kw": HEATER_KW_PER_ROOM.value,
                    "hours": HEATING_HOURS_PER_DAY.value,
                    "days": HEATING_SEASON_DAYS,
                },
            ),
            Assumption(key="ranges_factor_only"),
            Assumption(key="heating_indoor_not_counted"),
            *([Assumption(key="biogenic_co2")] if fuel == "wood" else []),
            *(
                [Assumption(key="grid", params={"country": ctx.country_code or "world"})]
                if to_fuel in em.ELECTRIC
                else []
            ),
        ],
        sources=[
            HEATER_KW_PER_ROOM.source,
            *([grid_intensity(ctx.country_code).source] if to_fuel in em.ELECTRIC else []),
        ],
    )


def _heat_eff(fuel: str) -> Factor:
    return HEATING_EFFICIENCY[fuel]


# ---------------------------------------------------------- cooking switches --

# Kitchen air (Shupler 2018, 24-h, rural South Asia) by current fuel -> alternative.
KITCHEN_KEY: dict[str, str] = {
    "biomass": "wood",
    "coal": "coal",
    "lpg": "gas",
    "gas": "gas",
    "electric": "gas",
    "induction": "gas",
    "improved_biomass": "improved",
}


def cooking_options(profile: Profile) -> list[str]:
    fuel = profile.home.cooking_fuel
    if fuel in (CookingFuel.BIOMASS, CookingFuel.COAL):
        options = ["lpg", "induction"]
        if fuel is CookingFuel.BIOMASS:
            options.append("improved_biomass")
        return options
    if fuel is CookingFuel.KEROSENE:
        return ["lpg", "induction"]
    return []


def kitchen_air_reduction(from_fuel: str, to_fuel: str) -> Range | None:
    """% lower 24-h kitchen PM2.5 (Shupler 2018 Table 1); None where the data doesn't cover it."""
    a, b = KITCHEN_KEY.get(from_fuel), KITCHEN_KEY.get(to_fuel)
    if a is None or b is None or a == b:
        return None
    before, after = KITCHEN_PM25[a], KITCHEN_PM25[b]
    # Most favourable: dirtiest "before" with cleanest "after", and vice versa.
    best = 100 * (1 - after.low / before.high)
    worst = 100 * (1 - after.high / before.low)
    return Range.of(worst, best, 0)


def cooking_switch(ctx: Context, to_fuel: str) -> ImpactEstimate:
    fuel = ctx.profile.home.cooking_fuel.value
    kg_week = ctx.profile.home.cooking_fuel_kg_per_week
    exposure = kitchen_air_reduction(fuel, to_fuel)
    assumptions = (
        [Assumption(key="kitchen_air")] if exposure else [Assumption(key="kitchen_air_unknown")]
    )
    sources = [KITCHEN_PM25["wood"].source] if exposure else []
    avoided: Emission | None = None
    cost: CostDelta | None = None
    if kg_week and fuel in COOKING_EFFICIENCY and to_fuel in COOKING_EFFICIENCY:
        combustion = FUELS[em.FUEL_FOR.get(fuel, fuel)]
        # Known input: this week's fuel, at central calorific value and stove efficiency.
        fuel_kwh = Tri.point(kg_week * combustion.kwh_per_kg.value)
        useful = fuel_kwh * COOKING_EFFICIENCY[fuel].value
        avoided = em.cooking(fuel, useful, ctx.country_code) - em.cooking(
            to_fuel, useful, ctx.country_code
        )
        to_energy = em.energy_input(useful, COOKING_EFFICIENCY[to_fuel])
        unit = f"kg_{em.FUEL_FOR.get(fuel, fuel)}"
        if em.FUEL_FOR.get(to_fuel, to_fuel) == em.FUEL_FOR.get(fuel, fuel):
            # Same fuel, better stove (e.g. improved biomass): one net saving.
            saved = kg_week - em.fuel_mass_kg(to_fuel, to_energy).mid
            quantities = [Quantity(amount=Range.of(saved, saved, 1), unit=unit)]
        else:
            quantities = [Quantity(amount=Range.of(kg_week, kg_week, 1), unit=unit)]
            if to_fuel in em.ELECTRIC:
                used = -to_energy.mid
                quantities.append(Quantity(amount=Range.of(used, used, 0), unit="kwh_electricity"))
            else:
                used = -em.fuel_mass_kg(to_fuel, to_energy).mid
                quantities.append(Quantity(amount=Range.of(used, used, 1), unit=f"kg_{to_fuel}"))
        cost = CostDelta(period="week", quantities=quantities)
        assumptions.append(Assumption(key="cooking_fuel_use", params={"kg": kg_week, "fuel": fuel}))
        assumptions.append(Assumption(key="ranges_factor_only"))
        if fuel == "biomass":
            assumptions.append(Assumption(key="biogenic_co2"))
    else:
        assumptions.append(Assumption(key="cooking_fuel_unknown"))
    return _estimate(
        f"cooking_{fuel}_to_{to_fuel}",
        exposure=exposure,
        avoided=avoided,
        period="week",
        cost=cost,
        confidence="medium" if exposure else "low",
        assumptions=assumptions,
        sources=sources,
    )


# ------------------------------------------------------------- open burning --

BURNING_REFERENCE_KG = 10.0


def stop_burning(kind: str) -> ImpactEstimate:
    avoided = em.burning(kind, BURNING_REFERENCE_KG)
    return _estimate(
        f"stop_burning_{kind}",
        avoided=avoided,
        period="once",
        confidence="medium" if kind == "garbage" else "low",
        assumptions=[Assumption(key="per_10kg"), Assumption(key=f"burning_{kind}")],
        sources=[],
    )


# ---------------------------------------------------------------- everything --


def compute_impacts(ctx: Context) -> list[ImpactEstimate]:
    """All estimates that apply to this household, in a stable order."""
    estimates: list[ImpactEstimate | None] = [
        exercise_in_best_window(ctx),
        purifier_in_bedroom(ctx),
        respirator_outside(ctx),
        car_recirculation(ctx),
        seal_home(ctx),
        *(commute_switch(ctx, m) for m in commute_options(ctx.profile)),
        *(heating_switch(ctx, f) for f in heating_options(ctx.profile)),
        *(cooking_switch(ctx, f) for f in cooking_options(ctx.profile)),
        *(
            (stop_burning("leaves"), stop_burning("garbage"))
            if ctx.profile.lifestyle.burns_waste_or_leaves
            else ()
        ),
    ]
    return [e for e in estimates if e is not None]
