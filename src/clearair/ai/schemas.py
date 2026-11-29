"""Output schemas shared by the LLM and the rule-based fallback planner.

Both produce exactly these models, so the UI renders AI and fallback output identically.
Field names are camelCase on the wire (what the model is asked to return). The model may only
*reference* impact estimates via `impactRef`; the server attaches the real numbers after
validation and drops unknown references, so the LLM never writes impact numbers itself.
"""

from typing import Literal, cast

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

RiskLevel = Literal["low", "moderate", "high", "very_high"]
BlockLocation = Literal["indoor", "outdoor", "transit"]
HackTier = Literal["free", "low_cost", "investment"]
SwapCategory = Literal["heating", "cooking", "transport", "energy", "waste"]

TIME = r"^([01]\d|2[0-3]):[0-5]\d$"


class _Schema(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="ignore")


class TimeBlock(_Schema):
    start: str = Field(pattern=TIME)
    end: str = Field(pattern=TIME)
    activity: str = Field(min_length=1, max_length=120)
    location: BlockLocation
    risk_level: RiskLevel
    advice: str = Field(min_length=1, max_length=400)
    reason: str | None = Field(default=None, max_length=300)
    alternative: str | None = Field(default=None, max_length=300)
    lower_emission_option: str | None = Field(default=None, max_length=300)
    impact_ref: str | None = None


class Action(_Schema):
    title: str = Field(min_length=1, max_length=120)
    detail: str = Field(min_length=1, max_length=400)
    reason: str | None = Field(default=None, max_length=300)
    personal_benefit: str | None = Field(default=None, max_length=300)
    environmental_benefit: str | None = Field(default=None, max_length=300)
    evidence: str | None = Field(default=None, max_length=300)
    alternative: str | None = Field(default=None, max_length=300)
    impact_ref: str | None = None


class DailyPlan(_Schema):
    summary: str = Field(min_length=1, max_length=600)
    time_blocks: list[TimeBlock] = Field(min_length=1, max_length=16)
    top_three_actions: list[Action] = Field(min_length=1, max_length=3)
    health_notes: list[str] = Field(default_factory=list, max_length=6)


class Hack(_Schema):
    title: str = Field(min_length=1, max_length=120)
    tier: HackTier
    steps: list[str] = Field(min_length=1, max_length=8)
    estimated_cost: str = Field(max_length=120)
    reason: str | None = Field(default=None, max_length=300)
    personal_benefit: str | None = Field(default=None, max_length=300)
    evidence: str | None = Field(default=None, max_length=300)
    alternative: str | None = Field(default=None, max_length=300)
    impact_ref: str | None = None
    caution: str | None = Field(default=None, max_length=300)


class IndoorHacks(_Schema):
    hacks: list[Hack] = Field(min_length=1, max_length=16)


class Swap(_Schema):
    category: SwapCategory
    current: str = Field(min_length=1, max_length=120)
    alternative: str = Field(min_length=1, max_length=120)
    feasibility_notes: str = Field(max_length=400)
    personal_benefit: str | None = Field(default=None, max_length=300)
    environmental_benefit: str | None = Field(default=None, max_length=300)
    evidence: str | None = Field(default=None, max_length=300)
    alternative_option: str | None = Field(default=None, max_length=300)
    impact_ref: str | None = None
    first_step: str = Field(min_length=1, max_length=300)


class Alternatives(_Schema):
    swaps: list[Swap] = Field(min_length=1, max_length=12)


class ChatReply(_Schema):
    answer: str = Field(min_length=1, max_length=900)


class WeeklySummaryOutput(_Schema):
    headline: str = Field(min_length=1, max_length=300)
    highlights: list[str] = Field(min_length=1, max_length=5)
    next_week_tips: list[str] = Field(min_length=1, max_length=4)
    data_note: str = Field(min_length=1, max_length=300)


Output = DailyPlan | IndoorHacks | Alternatives | ChatReply | WeeklySummaryOutput


# Fields holding items that may carry an impactRef.
_REF_LISTS = ("time_blocks", "top_three_actions", "hacks", "swaps")


def drop_unknown_refs[T: Output](output: T, valid_ids: set[str]) -> T:
    """Remove any impactRef the server didn't compute (the model must not invent impacts)."""
    update: dict[str, list[BaseModel]] = {}
    for name in _REF_LISTS:
        items: list[TimeBlock | Action | Hack | Swap] | None = getattr(output, name, None)
        if items is None:
            continue
        update[name] = [
            item
            if item.impact_ref is None or item.impact_ref in valid_ids
            else item.model_copy(update={"impact_ref": None})
            for item in items
        ]
    # model_copy preserves the concrete class; mypy only sees the union bound.
    return cast(T, output.model_copy(update=update))
