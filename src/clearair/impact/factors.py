"""Cited constants for the deterministic impact engine.

Every number the app shows (or hands to the LLM to explain) traces back to a `Factor`
here: a central value, a plausible range, a unit, a source, and an honest note on
uncertainty. Phase 3 adds emission factors and the full exposure model; Phase 2 only
needs the closed-home infiltration ratio for the ventilation-window logic.
"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Factor:
    value: float
    low: float
    high: float
    unit: str
    source: str
    note: str

    def __post_init__(self) -> None:
        if not self.low <= self.value <= self.high:
            raise ValueError(
                f"Factor value {self.value} outside its range [{self.low}, {self.high}]"
            )


# --------------------------------------------------------------- infiltration --

INFILTRATION_CLOSED_HOME = Factor(
    value=0.6,
    low=0.5,
    high=0.7,
    unit="indoor/outdoor PM2.5 ratio",
    source=(
        "Chen C. & Zhao B. (2011), 'Review of relationship between indoor and outdoor "
        "particles: I/O ratio, infiltration factor and penetration factor', Atmospheric "
        "Environment 45(2):275-288"
    ),
    note=(
        "Fraction of outdoor PM2.5 that ends up indoors in a home with windows closed and no "
        "indoor sources or filtration. Varies widely with building tightness, air exchange "
        "rate and particle size; leaky or informal housing can be close to 1.0."
    ),
)
