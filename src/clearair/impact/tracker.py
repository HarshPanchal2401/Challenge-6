"""Cumulative impact of the actions a household logs ("I did this today").

Pure arithmetic on the impact engine's estimates, so totals are facts, not AI output. Each log
credits one day of the action: an estimate stated per week counts 1/7 per logged day, per season
1/90, and so on. Exposure percentages are not summed (they don't add up across days).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from clearair.impact.models import ImpactEstimate, Period, Range

PERIOD_DAYS: dict[Period, int] = {"day": 1, "week": 7, "month": 30, "season": 90, "once": 1}
MAX_LOGS = 366


@dataclass(frozen=True)
class Totals:
    co2e_kg: Range | None
    pm25_g: Range | None
    actions: int  # total logs across all actions


def _sum(parts: list[Range]) -> Range | None:
    if not parts:
        return None
    return Range.of(sum(p.low for p in parts), sum(p.high for p in parts), 1)


def totals(impacts: Sequence[ImpactEstimate], counts: Mapping[str, int]) -> Totals:
    co2e: list[Range] = []
    pm25: list[Range] = []
    actions = 0
    for est in impacts:
        n = max(0, min(counts.get(est.id, 0), MAX_LOGS))
        if not n:
            continue
        actions += n
        per_log = n / PERIOD_DAYS[est.period]
        if est.co2e_avoided_kg:
            co2e.append(est.co2e_avoided_kg.scaled(per_log, 3))
        if est.pm25_avoided_g:
            pm25.append(est.pm25_avoided_g.scaled(per_log, 3))
    return Totals(_sum(co2e), _sum(pm25), actions)
