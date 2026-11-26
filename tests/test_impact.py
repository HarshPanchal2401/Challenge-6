"""Impact engine: factors, emissions arithmetic, scenarios (on the recorded Delhi forecast)."""

from dataclasses import fields
from itertools import pairwise

import pytest

from clearair.air.summary import summarize
from clearair.i18n import load_messages
from clearair.impact import emissions as em
from clearair.impact import factors as fx
from clearair.impact.emissions import Tri
from clearair.impact.exposure import Micro
from clearair.impact.models import ImpactEstimate, Range
from clearair.impact.scenarios import (
    Context,
    Routine,
    baseline_routine,
    commute_options,
    compute_impacts,
    context_for,
    cooking_options,
    heating_options,
    kitchen_air_reduction,
)
from clearair.profile import Profile
from tests.fakes import NOW
from tests.test_summary import fixture_forecast

MESSAGES = load_messages("en")

# ------------------------------------------------------------------ factors --


def all_factors() -> list[fx.Factor]:
    found: list[fx.Factor] = [v for v in vars(fx).values() if isinstance(v, fx.Factor)]
    for table in (
        fx.EXPOSURE_RATIOS,
        fx.GRID_INTENSITY,
        fx.HEATING_EFFICIENCY,
        fx.COOKING_EFFICIENCY,
        fx.KITCHEN_PM25,
    ):
        found += list(table.values())
    for tf in [*fx.TRANSPORT.values(), *fx.TRANSPORT_INDIA.values()]:
        found += [f for f in (tf.co2e_kg, tf.kwh, tf.pm25_g) if f is not None]
    for fuel in fx.FUELS.values():
        found += [getattr(fuel, f.name) for f in fields(fuel)]
    return found


def test_every_factor_is_sourced_ranged_and_explained() -> None:
    factors = all_factors()
    assert len(factors) > 60
    for f in factors:
        assert f.low <= f.value <= f.high
        assert f.low >= 0
        assert f.unit and f.source and len(f.note) > 10, f


def test_fuel_unit_conversions_match_ipcc_and_eea() -> None:
    # IPCC: other bituminous coal 94,600 kg CO2/TJ -> 0.3406 kg/kWh (+ CH4/N2O as CO2e).
    coal = fx.FUELS["coal"]
    co2_only = 94_600 / fx.KWH_PER_TJ
    ch4_n2o = (300 * fx.GWP_CH4_FOSSIL + 1.5 * fx.GWP_N2O) / fx.KWH_PER_TJ
    assert coal.co2e_kg_per_kwh.value == pytest.approx(co2_only + ch4_n2o)
    assert co2_only == pytest.approx(0.3406, abs=1e-4)
    # EEA: conventional wood stove 740 g/GJ -> 2.664 g/kWh; IPCC wood NCV 15.6 MJ/kg.
    assert fx.FUELS["wood"].pm25_g_per_kwh.value == pytest.approx(2.664, abs=1e-3)
    assert fx.FUELS["wood"].kwh_per_kg.value == pytest.approx(15.6 / 3.6)
    # Wood counts CH4 + N2O only (biogenic CO2 excluded): far below coal.
    assert fx.FUELS["wood"].co2e_kg_per_kwh.value < 0.05


def test_transport_lookup_and_india_overrides() -> None:
    assert fx.transport_factor("bus", "IN").co2e_kg is not None
    assert fx.transport_factor("bus", "IN").co2e_kg.value == pytest.approx(0.015161)
    assert fx.transport_factor("bus", "PL") is fx.TRANSPORT["bus"]
    assert fx.TRANSPORT["auto_rickshaw"].pm25_g is None  # not verified -> never claimed
    assert fx.grid_intensity("ZZ") is fx.GRID_WORLD
    assert fx.grid_intensity("NP").value < 0.05  # hydro


# ---------------------------------------------------------------- emissions --


def test_tri_and_range_helpers() -> None:
    t = Tri(1, 2, 3)
    assert (t + t) == Tri(2, 4, 6) and (t - t) == Tri.zero() and t * 2 == Tri(2, 4, 6)
    assert Tri(3, 1, 2).range() == Range(low=1, high=3)
    assert Tri.point(5) == Tri(5, 5, 5)
    assert Range.of(-0.001, 0.4, 2).low == 0.0 and str(Range.of(-0.001, 0.4, 2).low) == "0.0"
    with pytest.raises(ValueError):
        Range(low=2, high=1)


def test_travel_emissions() -> None:
    car = em.travel("car_petrol", 100, "PL")
    assert car.co2e_kg is not None and car.co2e_kg.mid == pytest.approx(100 * (0.16272 + 0.04599))
    assert em.travel("walk", 10, "IN").co2e_kg == Tri.zero()
    assert em.travel("walk", 10, "IN").pm25_g == Tri.zero()
    ev = em.travel("car_ev", 100, "IN")
    assert ev.co2e_kg is not None
    assert ev.co2e_kg.mid == pytest.approx(100 * 0.20656 * 0.66568)
    assert em.travel("auto_rickshaw", 10, "IN").pm25_g is None
    assert em.travel("bus", 0, None) == em.ZERO


def test_heating_and_cooking_emissions() -> None:
    useful = Tri.point(100)
    wood = em.heating("wood", useful, "PL")
    assert wood.pm25_g is not None and wood.pm25_g.mid == pytest.approx(
        100 / 0.45 * 2.664, rel=1e-3
    )
    electric = em.heating("electric", useful, "PL")
    assert electric.pm25_g == Tri.zero()
    assert electric.co2e_kg is not None and electric.co2e_kg.mid == pytest.approx(100 * 0.59081)
    hp = em.heating("heat_pump", useful, "PL")
    assert hp.co2e_kg is not None and hp.co2e_kg.mid == pytest.approx(100 / 2.6 * 0.59081)
    induction = em.cooking("induction", useful, "IN")
    assert induction.co2e_kg is not None and induction.co2e_kg.mid == pytest.approx(
        100 / 0.85 * 0.66568
    )
    assert em.fuel_mass_kg("lpg", Tri.point(131.4)).mid == pytest.approx(131.4 / (47.3 / 3.6))


def test_burning_never_claims_co2() -> None:
    garbage = em.burning("garbage", 10)
    assert garbage.co2e_kg is None
    assert garbage.pm25_g == Tri(41, 98, 155)
    assert em.burning("leaves", 1).pm25_g == Tri(5, 19, 46)


def test_emission_difference_propagates_unknowns() -> None:
    known = em.travel("car_petrol", 10, None)
    unknown_pm = em.travel("auto_rickshaw", 10, "IN")
    diff = known - unknown_pm
    assert diff.co2e_kg is not None and diff.pm25_g is None
    assert (known * 2).co2e_kg == known.co2e_kg * 2  # type: ignore[operator]


# ---------------------------------------------------------------- scenarios --

FULL_PROFILE = {
    "household": {"adults": 2, "children": 1, "conditions": ["asthma"]},
    "home": {
        "homeType": "house",
        "windowSealing": "poor",
        "heatingFuel": "wood",
        "heatedRooms": 2,
        "cookingFuel": "biomass",
        "cookingFuelKgPerWeek": 20,
    },
    "lifestyle": {
        "commuteMode": "car_petrol",
        "commuteKmOneWay": 10,
        "commuteDaysPerWeek": 5,
        "outdoorExercise": "daily",
        "exerciseTime": "morning",
        "burnsWasteOrLeaves": True,
        "budget": "moderate",
    },
}


@pytest.fixture(scope="module")
def delhi_ctx() -> Context:
    forecast = fixture_forecast("delhi")
    summary = summarize(forecast, NOW, fetched_at=NOW)
    return context_for(Profile.model_validate(FULL_PROFILE), forecast, summary, "IN")


@pytest.fixture(scope="module")
def impacts(delhi_ctx: Context) -> dict[str, ImpactEstimate]:
    return {e.id: e for e in compute_impacts(delhi_ctx)}


def test_routine_segments_cover_the_day() -> None:
    routine = baseline_routine(Profile.model_validate(FULL_PROFILE))
    segs = routine.segments()
    assert segs[0][0] == 0 and segs[-1][1] == 24
    assert all(a[1] == b[0] for a, b in pairwise(segs))  # contiguous
    micros = {m for _, _, m in segs}
    assert {Micro.HOME_LEAKY, Micro.CAR_OPEN, Micro.OUTDOOR, Micro.HOME_CLOSED} <= micros
    assert routine.commute_hours == pytest.approx(10 / 25)


def test_routine_without_commute_or_exercise() -> None:
    routine = baseline_routine(Profile())
    assert routine.transit is None and routine.exercise_at is None
    assert {m for _, _, m in routine.segments()} == {Micro.HOME_CLOSED}
    assert isinstance(routine, Routine)


def test_options_depend_on_profile() -> None:
    p = Profile.model_validate(FULL_PROFILE)
    assert commute_options(p) == ["bus", "metro"]
    short = p.model_copy(
        update={"lifestyle": p.lifestyle.model_copy(update={"commute_km_one_way": 2})}
    )
    assert commute_options(short) == ["walk", "cycle", "bus", "metro"]
    assert heating_options(p) == ["electric", "heat_pump", "lpg"]
    tight = p.model_copy(update={"lifestyle": p.lifestyle.model_copy(update={"budget": "tight"})})
    assert "heat_pump" not in heating_options(tight)
    assert cooking_options(p) == ["lpg", "induction", "improved_biomass"]
    assert (
        commute_options(Profile()) == []
        and heating_options(Profile()) == []
        and cooking_options(Profile()) == []
    )


def test_expected_scenarios_apply(impacts: dict[str, ImpactEstimate]) -> None:
    assert {
        "purifier_bedroom",
        "respirator_outside",
        "car_recirculation",
        "seal_gaps",
        "commute_car_petrol_to_bus",
        "commute_car_petrol_to_metro",
        "heating_wood_to_electric",
        "heating_wood_to_lpg",
        "cooking_biomass_to_lpg",
        "cooking_biomass_to_improved_biomass",
        "stop_burning_leaves",
        "stop_burning_garbage",
    } <= impacts.keys()


def test_exposure_estimates_are_plausible(impacts: dict[str, ImpactEstimate]) -> None:
    purifier = impacts["purifier_bedroom"].exposure_reduction_pct
    assert purifier is not None and 10 < purifier.low <= purifier.high < 70
    mask = impacts["respirator_outside"].exposure_reduction_pct
    assert mask is not None and 0 < mask.low <= mask.high < 50
    assert impacts["seal_gaps"].confidence == "low"


def test_commute_switch_numbers(impacts: dict[str, ImpactEstimate]) -> None:
    metro = impacts["commute_car_petrol_to_metro"]
    assert metro.period == "week"
    assert metro.co2e_avoided_kg is not None and metro.co2e_avoided_kg.low > 0
    assert metro.cost_delta is not None
    assert metro.cost_delta.quantities[0].unit == "km_driven"
    assert metro.cost_delta.quantities[0].amount.low == 100  # 10 km x 2 x 5 days
    assert any(a.key == "travel_alone" for a in metro.assumptions)


def test_heating_switch_is_honest_about_trade_offs(impacts: dict[str, ImpactEstimate]) -> None:
    electric = impacts["heating_wood_to_electric"]
    # Far less smoke, but more CO2e on India's coal-heavy grid (wood's biogenic CO2 isn't counted).
    assert electric.pm25_avoided_g is not None and electric.pm25_avoided_g.low > 1000
    assert electric.co2e_avoided_kg is not None and electric.co2e_avoided_kg.high < 0
    assert electric.confidence == "low"
    keys = {a.key for a in electric.assumptions}
    assert {"heating_demand", "biogenic_co2", "grid", "heating_indoor_not_counted"} <= keys


def test_cooking_switch(impacts: dict[str, ImpactEstimate]) -> None:
    lpg = impacts["cooking_biomass_to_lpg"]
    assert lpg.exposure_reduction_pct == kitchen_air_reduction("biomass", "lpg")
    assert lpg.exposure_reduction_pct is not None and (
        lpg.exposure_reduction_pct.low,
        lpg.exposure_reduction_pct.high,
    ) == (70, 77)
    assert lpg.cost_delta is not None
    units = [q.unit for q in lpg.cost_delta.quantities]
    assert units == ["kg_wood", "kg_lpg"]
    improved = impacts["cooking_biomass_to_improved_biomass"]
    assert improved.cost_delta is not None and [q.unit for q in improved.cost_delta.quantities] == [
        "kg_wood"
    ]
    assert improved.cost_delta.quantities[0].amount.low == pytest.approx(
        20 * (1 - 0.15 / 0.25), abs=0.1
    )


def test_cooking_without_fuel_use_has_exposure_only(delhi_ctx: Context) -> None:
    profile = delhi_ctx.profile
    no_kg = profile.model_copy(
        update={"home": profile.home.model_copy(update={"cooking_fuel_kg_per_week": None})}
    )
    ctx = context_for(no_kg, delhi_ctx.forecast, delhi_ctx.summary, "IN")
    est = {e.id: e for e in compute_impacts(ctx)}["cooking_biomass_to_lpg"]
    assert est.exposure_reduction_pct is not None
    assert est.co2e_avoided_kg is None and est.pm25_avoided_g is None
    assert any(a.key == "cooking_fuel_unknown" for a in est.assumptions)


def test_kitchen_air_reduction_coverage() -> None:
    assert kitchen_air_reduction("kerosene", "lpg") is None  # no kitchen data for kerosene
    assert kitchen_air_reduction("lpg", "induction") is None  # same kitchen category
    coal = kitchen_air_reduction("coal", "lpg")
    assert coal is not None and 60 < coal.low <= coal.high < 75


def test_minimal_household_gets_only_relevant_scenarios(delhi_ctx: Context) -> None:
    ctx = context_for(Profile(), delhi_ctx.forecast, delhi_ctx.summary, None)
    ids = {e.id for e in compute_impacts(ctx)}
    assert ids == {"purifier_bedroom"}  # no commute, exercise, burning or combustion fuels


def test_every_assumption_and_unit_has_english_copy(impacts: dict[str, ImpactEstimate]) -> None:
    for e in impacts.values():
        for a in e.assumptions:
            assert f"assumptions.{a.key}" in MESSAGES, a.key
        if e.cost_delta:
            for q in e.cost_delta.quantities:
                assert f"units.{q.unit}" in MESSAGES, q.unit
        assert e.sources, e.id


def test_estimates_serialise_camel_case(impacts: dict[str, ImpactEstimate]) -> None:
    payload = impacts["commute_car_petrol_to_metro"].model_dump(by_alias=True)
    assert {
        "id",
        "exposureReductionPct",
        "pm25AvoidedG",
        "co2eAvoidedKg",
        "costDelta",
        "confidence",
    } <= payload.keys()
