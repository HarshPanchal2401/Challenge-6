"""Structured outputs of the impact engine.

Numbers are always ranges (low/high) so the UI and the LLM never present false precision.
Assumptions are message keys + parameters, so they can be shown in the user's language.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel

Confidence = Literal["low", "medium", "high"]
Period = Literal["day", "week", "month", "season", "once"]


class _Model(BaseModel):
    # camelCase on the wire (matches the spec / LLM schemas), snake_case in Python.
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, frozen=True)


class Range(_Model):
    low: float
    high: float

    @model_validator(mode="after")
    def _ordered(self) -> "Range":
        if self.low > self.high:
            raise ValueError(f"range low {self.low} > high {self.high}")
        return self

    @classmethod
    def of(cls, a: float, b: float, digits: int = 2) -> "Range":
        lo, hi = sorted((a, b))
        # "+ 0.0" turns a rounded -0.0 into 0.0 so it never displays as "-0".
        return cls(low=round(lo, digits) + 0.0, high=round(hi, digits) + 0.0)

    def scaled(self, factor: float, digits: int = 2) -> "Range":
        return Range.of(self.low * factor, self.high * factor, digits)

    @property
    def mid(self) -> float:
        return (self.low + self.high) / 2


class Quantity(_Model):
    """A physical amount saved (or spent, if negative): kWh, litres, kg, km driven..."""

    amount: Range
    unit: str  # message key under units.*, e.g. "kwh", "km_driven", "kg_wood"


class CostDelta(_Model):
    """Money and/or physical quantities over a period. Positive = saving.

    `amount` is set only when we have a price (user-set local prices, Phase 4); otherwise the
    saving is expressed in physical quantities, which are always known.
    """

    amount: Range | None = None
    currency: str | None = None
    period: Period
    quantities: list[Quantity] = Field(default_factory=list)
    upfront: Range | None = None  # one-off cost (e.g. buying a purifier)
    upfront_currency: str | None = None


class Assumption(_Model):
    key: str  # message key under assumptions.*
    params: dict[str, str | float | int] = Field(default_factory=dict)


class ImpactEstimate(_Model):
    id: str  # stable id the LLM may reference as impactRef
    exposure_reduction_pct: Range | None = None  # personal PM2.5 exposure, % of the day/period
    pm25_avoided_g: Range | None = None  # PM2.5 not emitted, grams per period
    co2e_avoided_kg: Range | None = Field(
        default=None, alias="co2eAvoidedKg"
    )  # CO2-equivalent not emitted, kg per period
    cost_delta: CostDelta | None = None
    period: Period = "day"
    confidence: Confidence
    assumptions: list[Assumption] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
