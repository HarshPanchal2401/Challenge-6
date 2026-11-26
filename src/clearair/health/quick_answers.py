"""Rule-based answers for the dashboard's quick toggles (no AI call).

The thresholds follow the EPA cautionary statements for particle pollution: children are an
EPA sensitive group, so outdoor play is limited from "Unhealthy for sensitive groups" and
moved indoors from "Unhealthy". The mask rule is a ClearAir heuristic consistent with that
guidance; masks only help if they are well-fitted respirators (N95/KN95/FFP2).
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum

from clearair.air.summary import AirSummary

HOUR = timedelta(hours=1)


class Answer(StrEnum):
    YES = "yes"
    LIMITED = "limited"
    NO = "no"


@dataclass(frozen=True, slots=True)
class QuickAnswer:
    question: str  # message key under quick.<question>
    answer: Answer
    reason: str  # message key
    params: dict[str, object] = field(default_factory=dict)


def mask_needed(level: int, sensitive_household: bool) -> QuickAnswer:
    if level >= 3:
        return QuickAnswer("mask", Answer.YES, "quick.mask.yes")
    if level == 2:
        answer = Answer.YES if sensitive_household else Answer.LIMITED
        return QuickAnswer("mask", answer, "quick.mask.sensitive")
    return QuickAnswer("mask", Answer.NO, "quick.mask.no")


def kids_outdoor_play(level: int) -> QuickAnswer:
    if level <= 1:
        return QuickAnswer("kids_play", Answer.YES, "quick.kids_play.yes")
    if level == 2:
        return QuickAnswer("kids_play", Answer.LIMITED, "quick.kids_play.limited")
    return QuickAnswer("kids_play", Answer.NO, "quick.kids_play.no")


def safe_to_ventilate(summary: AirSummary, now: datetime) -> QuickAnswer:
    """Yes inside a ventilation window (or when air is Good); otherwise say when the next one is."""
    vent = [w for w in summary.windows if w.kind == "ventilate"]
    if any(w.start <= now < w.end for w in vent) or summary.current.us.level == 0:
        return QuickAnswer("ventilate", Answer.YES, "quick.ventilate.yes")
    upcoming = [w for w in vent if w.start > now]
    if upcoming:
        return QuickAnswer(
            "ventilate",
            Answer.NO,
            "quick.ventilate.later",
            {"start": upcoming[0].start, "end": upcoming[0].end},
        )
    return QuickAnswer("ventilate", Answer.NO, "quick.ventilate.no")


def all_answers(summary: AirSummary, now: datetime, sensitive_household: bool) -> list[QuickAnswer]:
    level = summary.current.us.level
    return [
        mask_needed(level, sensitive_household),
        safe_to_ventilate(summary, now),
        kids_outdoor_play(level),
    ]
