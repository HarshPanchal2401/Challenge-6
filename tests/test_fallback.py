"""Rule-based fallback: valid schemas, real impact refs, complete copy, sensible plans."""

import re
from datetime import timedelta
from itertools import pairwise

import pytest

from clearair.ai.fallback import fallback_alternatives, fallback_hacks, fallback_plan
from clearair.ai.schemas import Alternatives, DailyPlan, IndoorHacks, drop_unknown_refs
from clearair.air.summary import AirSummary, summarize
from clearair.i18n import translator
from clearair.impact.scenarios import Context, compute_impacts, context_for
from clearair.profile import Profile
from tests.fakes import NOW
from tests.test_impact import FULL_PROFILE
from tests.test_summary import fixture_forecast

t = translator("en")


def build(
    profile: Profile, city: str = "delhi", country: str | None = "IN"
) -> tuple[Context, AirSummary]:
    forecast = fixture_forecast(city)
    summary = summarize(forecast, NOW, fetched_at=NOW)
    return context_for(profile, forecast, summary, country), summary


@pytest.fixture(scope="module")
def full() -> tuple[Context, AirSummary]:
    return build(Profile.model_validate(FULL_PROFILE))


def outputs(ctx: Context, summary: AirSummary):
    impacts = compute_impacts(ctx)
    return (
        impacts,
        fallback_plan(summary, ctx.profile, impacts, t),
        fallback_hacks(ctx.profile, impacts, t),
        fallback_alternatives(ctx.profile, impacts, t),
    )


def test_outputs_validate_against_schemas(full: tuple[Context, AirSummary]) -> None:
    _, plan, hacks, swaps = outputs(*full)
    assert DailyPlan.model_validate(plan.model_dump(by_alias=True))
    assert IndoorHacks.model_validate(hacks.model_dump(by_alias=True))
    assert Alternatives.model_validate(swaps.model_dump(by_alias=True))


def test_no_untranslated_keys_leak_into_text(full: tuple[Context, AirSummary]) -> None:
    _, plan, hacks, swaps = outputs(*full)
    text = plan.model_dump_json() + hacks.model_dump_json() + swaps.model_dump_json()
    assert "fallback." not in text and "health." not in text
    assert not re.search(r"\{[a-z_]+\}", text)  # no unfilled {placeholders}


def test_every_impact_ref_is_a_real_estimate(full: tuple[Context, AirSummary]) -> None:
    impacts, plan, hacks, swaps = outputs(*full)
    valid = {e.id for e in impacts}
    refs = [b.impact_ref for b in plan.time_blocks] + [a.impact_ref for a in plan.top_three_actions]
    refs += [h.impact_ref for h in hacks.hacks] + [s.impact_ref for s in swaps.swaps]
    assert {r for r in refs if r} <= valid
    assert drop_unknown_refs(plan, valid) == plan  # nothing to drop


def test_plan_timeline_is_ordered_and_non_overlapping(full: tuple[Context, AirSummary]) -> None:
    _, plan, _, _ = outputs(*full)
    blocks = plan.time_blocks
    assert blocks[0].start == "06:00" and blocks[-1].end == "23:59"
    assert [b.start for b in blocks] == sorted(b.start for b in blocks)
    for a, b in pairwise(blocks):
        assert a.end <= b.start
    activities = {b.activity for b in blocks}
    assert {"Morning at home", "Travel", "Work or school (indoors)", "Night"} <= activities


def test_plan_for_smoggy_delhi_is_cautious_and_includes_safety(
    full: tuple[Context, AirSummary],
) -> None:
    ctx, summary = full
    _, plan, _, _ = outputs(ctx, summary)
    assert summary.current.us.level >= 2
    assert any(b.risk_level in ("high", "very_high") for b in plan.time_blocks)
    assert len(plan.top_three_actions) == 3
    assert any("emergency care" in n for n in plan.health_notes)
    assert any("asthma" in n.lower() for n in plan.health_notes)  # household has asthma
    night = plan.time_blocks[-1]
    assert night.location == "indoor" and "carbon monoxide" in night.advice


def test_free_options_come_first_in_hacks(full: tuple[Context, AirSummary]) -> None:
    _, _, hacks, _ = outputs(*full)
    tiers = [h.tier for h in hacks.hacks]
    assert tiers == sorted(tiers, key=["free", "low_cost", "investment"].index)
    assert any("Myth" in h.title for h in hacks.hacks)  # houseplants myth is called out
    assert any(h.caution and "carbon monoxide" in h.caution for h in hacks.hacks)


def test_purifier_hack_uses_room_size_when_known() -> None:
    profile = Profile.model_validate(
        {**FULL_PROFILE, "home": {**FULL_PROFILE["home"], "sizeM2": 12}}
    )
    ctx, summary = build(profile)
    _, _, hacks, _ = outputs(ctx, summary)
    purifier = next(h for h in hacks.hacks if h.tier == "investment")
    assert any("m³/h" in s for s in purifier.steps)  # sized from 12 m²
    own = Profile.model_validate(
        {**FULL_PROFILE, "home": {**FULL_PROFILE["home"], "hasPurifier": True}}
    )
    _, _, hacks2, _ = outputs(*build(own))
    assert all(h.tier != "investment" for h in hacks2.hacks)


def test_alternatives_cover_categories_with_real_refs(full: tuple[Context, AirSummary]) -> None:
    _, _, _, swaps = outputs(*full)
    categories = {s.category for s in swaps.swaps}
    assert {"transport", "heating", "cooking", "waste"} <= categories
    assert all(s.first_step and s.feasibility_notes for s in swaps.swaps)


def test_minimal_household_still_gets_a_complete_plan() -> None:
    ctx, summary = build(Profile(), "krakow", "PL")
    impacts, plan, hacks, swaps = outputs(ctx, summary)
    assert plan.time_blocks and hacks.hacks
    assert [s.category for s in swaps.swaps] == ["energy"]  # generic swap, no invented impact
    assert swaps.swaps[0].impact_ref is None
    assert len(plan.top_three_actions) == 3
    assert {e.id for e in impacts} == {"purifier_bedroom"}


def test_clean_air_day_plan_is_relaxed() -> None:
    ctx, summary = build(Profile(), "krakow", "PL")
    summary = summary.model_copy(
        update={"windows": [w for w in summary.windows if w.kind != "ventilate"]}
    )
    plan = fallback_plan(summary, ctx.profile, [], t)
    assert all(b.risk_level in ("low", "moderate") for b in plan.time_blocks)
    assert "good day" in plan.summary or "Keep outdoor time" in plan.summary


def test_tomorrow_plan_uses_that_days_forecast(full: tuple[Context, AirSummary]) -> None:
    ctx, summary = full
    tomorrow = ctx.day + timedelta(days=1)
    plan = fallback_plan(summary, ctx.profile, compute_impacts(ctx), t, day=tomorrow)
    assert plan.time_blocks and DailyPlan.model_validate(plan.model_dump())


def test_best_windows_are_inserted_into_free_time() -> None:
    life = {"dayStart": "08:00", "dayEnd": "13:00", "outdoorExercise": "daily"}
    profile = Profile.model_validate({"lifestyle": life})
    ctx, summary = build(profile)
    plan = fallback_plan(summary, profile, compute_impacts(ctx), t)
    kinds = [b.activity for b in plan.time_blocks]
    assert "Exercise outdoors" in kinds  # today's best window falls after work
    blocks = plan.time_blocks
    assert all(a.end <= b.start for a, b in pairwise(blocks))  # still non-overlapping
    evening = [b for b in blocks if b.activity == "Evening at home and cooking"]
    assert len(evening) == 2  # the evening block was split around the window
    no_exercise = Profile.model_validate({"lifestyle": {**life, "outdoorExercise": "none"}})
    plan2 = fallback_plan(summary, no_exercise, [], t)
    assert "Best time outdoors" in [b.activity for b in plan2.time_blocks]
