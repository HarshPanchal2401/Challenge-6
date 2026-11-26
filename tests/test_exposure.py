"""Exposure model mechanics, with synthetic factors (real ones are tested in test_factors)."""

from datetime import UTC, datetime, timedelta

import pytest

from clearair.impact.exposure import (
    Block,
    Micro,
    exposure,
    outdoor_lookup,
    reduction_pct,
    value_of,
)
from clearair.impact.factors import Factor

T = datetime(2026, 11, 26, 0, 0, tzinfo=UTC)
H = timedelta(hours=1)


def f(low: float, mid: float, high: float) -> Factor:
    return Factor(
        value=mid,
        low=low,
        high=high,
        unit="ratio",
        source="test source " * 3,
        note="test note " * 3,
    )


RATIOS = {m: f(1, 1, 1) for m in Micro} | {
    Micro.HOME_CLOSED: f(0.5, 0.6, 0.7),
    Micro.HOME_PURIFIER: f(0.2, 0.3, 0.4),
    Micro.OUTDOOR: f(1, 1, 1),
}
FLAT_100 = outdoor_lookup({T + i * H: 100.0 for i in range(48)})


def test_value_of_picks_estimate() -> None:
    factor = f(1, 2, 3)
    assert [value_of(factor, e) for e in ("low", "central", "high")] == [1, 2, 3]


def test_exposure_is_hours_times_concentration() -> None:
    blocks = [Block(T, T + 2 * H, Micro.OUTDOOR), Block(T + 2 * H, T + 10 * H, Micro.HOME_CLOSED)]
    assert exposure(blocks, FLAT_100, RATIOS) == pytest.approx(2 * 100 + 8 * 60)
    assert exposure(blocks, FLAT_100, RATIOS, "low") == pytest.approx(2 * 100 + 8 * 50)


def test_partial_hours_use_the_right_hour_slot() -> None:
    hourly = outdoor_lookup({T: 100.0, T + H: 300.0})
    block = Block(T + timedelta(minutes=30), T + timedelta(minutes=90), Micro.OUTDOOR)
    assert block.hours == 1.0
    assert exposure([block], hourly, RATIOS) == pytest.approx(0.5 * 100 + 0.5 * 300)


def test_missing_outdoor_hours_are_skipped() -> None:
    hourly = outdoor_lookup({T: 100.0})
    assert exposure([Block(T, T + 3 * H, Micro.OUTDOOR)], hourly, RATIOS) == pytest.approx(100)


def test_indoor_source_increment_is_added() -> None:
    smoke = f(100, 200, 300)
    block = Block(T, T + H, Micro.HOME_CLOSED, increment=smoke)
    assert exposure([block], FLAT_100, RATIOS) == pytest.approx(60 + 200)


def test_reduction_range_spans_low_to_high_estimates() -> None:
    night = (T, T + 8 * H)
    current = [Block(*night, Micro.HOME_CLOSED)]
    suggested = [Block(*night, Micro.HOME_PURIFIER)]
    r = reduction_pct(current, suggested, FLAT_100, RATIOS)
    assert r is not None
    # low: 1 - 0.2/0.5 = 60%; central: 1 - 0.3/0.6 = 50%; high: 1 - 0.4/0.7 = 43%
    assert (r.low, r.high) == (43, 60)


def test_moving_exercise_to_a_cleaner_hour() -> None:
    hourly = outdoor_lookup({T + i * H: (200.0 if i < 12 else 50.0) for i in range(24)})
    current = [
        Block(T + 7 * H, T + 8 * H, Micro.OUTDOOR),
        Block(T + 14 * H, T + 15 * H, Micro.HOME_CLOSED),
    ]
    suggested = [
        Block(T + 7 * H, T + 8 * H, Micro.HOME_CLOSED),
        Block(T + 14 * H, T + 15 * H, Micro.OUTDOOR),
    ]
    r = reduction_pct(current, suggested, hourly, RATIOS)
    # central: (200 + 50*0.6) = 230 -> (200*0.6 + 50) = 170: 26%. low ratio 0.5: 225 -> 150: 33%.
    # high ratio 0.7: 235 -> 190: 19%.
    assert r is not None and (r.low, r.high) == (19, 33)


def test_worse_suggestion_gives_negative_reduction_and_empty_base_gives_none() -> None:
    a = [Block(T, T + H, Micro.HOME_CLOSED)]
    b = [Block(T, T + H, Micro.OUTDOOR)]
    r = reduction_pct(a, b, FLAT_100, RATIOS)
    assert r is not None and r.high < 0
    empty = outdoor_lookup({})
    assert reduction_pct(a, b, empty, RATIOS) is None
