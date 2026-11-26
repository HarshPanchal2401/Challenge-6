"""Impact tracker arithmetic: each logged day credits 1/period of the estimate."""

from clearair.impact.models import ImpactEstimate, Range
from clearair.impact.tracker import MAX_LOGS, totals


def est(id: str, period: str, co2e: tuple[float, float] | None, pm: tuple[float, float] | None):
    return ImpactEstimate(
        id=id,
        period=period,
        confidence="low",
        co2eAvoidedKg=Range.of(*co2e) if co2e else None,
        pm25_avoided_g=Range.of(*pm) if pm else None,
    )


def test_weekly_estimate_is_credited_per_day() -> None:
    result = totals([est("a", "week", (7, 14), (0.7, 1.4))], {"a": 3})
    assert result.actions == 3
    assert result.co2e_kg == Range.of(3, 6, 1)
    assert result.pm25_g == Range.of(0.3, 0.6, 1)


def test_sums_across_actions_and_ignores_unknown_or_zero_counts() -> None:
    impacts = [est("a", "day", (1, 2), None), est("b", "season", (90, 180), None)]
    result = totals(impacts, {"a": 2, "b": 90, "nope": 5, "c": 0})
    assert result.actions == 92
    assert result.co2e_kg == Range.of(92, 184, 1)
    assert result.pm25_g is None


def test_counts_are_capped_and_negatives_ignored() -> None:
    result = totals([est("a", "day", (1, 1), None)], {"a": 10_000})
    assert result.actions == MAX_LOGS
    assert totals([est("a", "day", (1, 1), None)], {"a": -4}).actions == 0


def test_nothing_logged_gives_empty_totals() -> None:
    result = totals([est("a", "day", (1, 2), (1, 2))], {})
    assert (result.actions, result.co2e_kg, result.pm25_g) == (0, None, None)
