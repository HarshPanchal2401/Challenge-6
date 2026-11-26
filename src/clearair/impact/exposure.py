"""Personal PM2.5 exposure: Σ(hours in a microenvironment x concentration there).

Concentration in a microenvironment = outdoor PM2.5 that hour x the microenvironment's
ratio (a cited `Factor` with a low/high range), plus any indoor-source increment (e.g. cooking
on a solid-fuel stove). Exposure is a concentration-time product in µg/m³·h; it does not model
breathing rates.

Reductions are reported as ranges: the comparison is evaluated with every ratio at its low,
central and high value, and the spread of the resulting percentages is returned.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Literal

from clearair.impact.factors import Factor
from clearair.impact.models import Range

HOUR = timedelta(hours=1)
Estimate = Literal["low", "central", "high"]
ESTIMATES: tuple[Estimate, ...] = ("low", "central", "high")


class Micro(StrEnum):
    HOME_CLOSED = "home_closed"  # windows shut, no filtration
    HOME_LEAKY = "home_leaky"  # poorly sealed / informal housing
    HOME_OPEN = "home_open"  # windows open
    HOME_PURIFIER = "home_purifier"  # room with a correctly sized HEPA purifier running
    OUTDOOR = "outdoor"  # urban background, away from traffic
    ROADSIDE = "roadside"  # walking along busy roads
    CYCLE = "cycle"  # cycling in traffic
    CAR_CLOSED = "car_closed"  # windows up, recirculation, cabin filter
    CAR_OPEN = "car_open"
    BUS = "bus"
    METRO = "metro"
    TWO_WHEELER = "two_wheeler"  # motorbike, scooter, auto-rickshaw


def value_of(factor: Factor, estimate: Estimate) -> float:
    return {"low": factor.low, "central": factor.value, "high": factor.high}[estimate]


@dataclass(frozen=True, slots=True)
class Block:
    start: datetime
    end: datetime
    micro: Micro
    increment: Factor | None = None  # extra µg/m³ from an indoor source during this block

    @property
    def hours(self) -> float:
        return (self.end - self.start) / HOUR


OutdoorAt = Callable[[datetime], float | None]


def outdoor_lookup(hourly: Mapping[datetime, float | None]) -> OutdoorAt:
    """Concentration for the hour slot containing `moment` (keys are hour starts)."""

    def at(moment: datetime) -> float | None:
        slot = moment.replace(minute=0, second=0, microsecond=0)
        return hourly.get(slot)

    return at


def _slices(block: Block) -> list[tuple[datetime, float]]:
    """Split a block at hour boundaries -> (moment inside the slice, hours in the slice)."""
    out: list[tuple[datetime, float]] = []
    cursor = block.start
    while cursor < block.end:
        next_hour = cursor.replace(minute=0, second=0, microsecond=0) + HOUR
        stop = min(next_hour, block.end)
        out.append((cursor, (stop - cursor) / HOUR))
        cursor = stop
    return out


def exposure(
    blocks: Sequence[Block],
    outdoor_at: OutdoorAt,
    ratios: Mapping[Micro, Factor],
    estimate: Estimate = "central",
) -> float:
    """Total exposure in µg/m³·h. Hours with no outdoor data are skipped (in both routines)."""
    total = 0.0
    for block in blocks:
        ratio = value_of(ratios[block.micro], estimate)
        extra = value_of(block.increment, estimate) if block.increment else 0.0
        for moment, hours in _slices(block):
            outdoor = outdoor_at(moment)
            if outdoor is None:
                continue
            total += hours * (outdoor * ratio + extra)
    return total


def reduction_pct(
    current: Sequence[Block],
    suggested: Sequence[Block],
    outdoor_at: OutdoorAt,
    ratios: Mapping[Micro, Factor],
    suggested_ratios: Mapping[Micro, Factor] | None = None,
) -> Range | None:
    """% by which `suggested` lowers exposure vs `current`, as a low-high range.

    `suggested_ratios` lets the suggestion change the ratios themselves (e.g. wearing a
    respirator outdoors). Negative values mean the suggestion would *increase* exposure.
    Returns None when the current routine has no measurable exposure.
    """
    results = []
    for estimate in ESTIMATES:
        base = exposure(current, outdoor_at, ratios, estimate)
        if base <= 0:
            return None
        new = exposure(suggested, outdoor_at, suggested_ratios or ratios, estimate)
        results.append(100 * (1 - new / base))
    return Range.of(min(results), max(results), digits=0)
