"""Fixture provider for tests and demos (no network)."""

import json
from collections.abc import AsyncIterator

from clearair.ai.provider import Kind, Message, Tier

# Fixture replies for MOCK_AI=true. They include one unknown impactRef on purpose, so the
# "drop references the server didn't compute" path is exercised in development too.
_MOCK: dict[Kind, dict[str, object]] = {
    "chat": {"answer": "[mock] Keep outdoor time to the cleaner hours and close windows at peaks."},
    "plan": {
        "summary": "[mock] A calm, practical day: keep outdoor time to the cleaner hours.",
        "timeBlocks": [
            {
                "start": "07:00",
                "end": "09:00",
                "activity": "Morning at home",
                "location": "indoor",
                "riskLevel": "moderate",
                "advice": "Keep windows closed while outdoor air is at its worst.",
                "impactRef": "not_a_real_id",
            }
        ],
        "topThreeActions": [
            {"title": "Use the cleanest hours", "detail": "Plan outdoor time around them."}
        ],
        "healthNotes": ["This is general information, not medical advice."],
    },
    "hacks": {
        "hacks": [
            {
                "title": "Seal the gaps",
                "tier": "free",
                "steps": ["Close windows during peaks.", "Use a rolled towel on door gaps."],
                "estimatedCost": "Free",
            }
        ]
    },
    "alternatives": {
        "swaps": [
            {
                "category": "transport",
                "current": "Driving alone",
                "alternative": "Metro or bus",
                "feasibilityNotes": "Works if a stop is within walking distance.",
                "firstStep": "Try it one day this week.",
            }
        ]
    },
}


class MockProvider:
    name = "mock"

    async def complete_json(self, *, kind: Kind, tier: Tier, system: str, user: str) -> str:
        return json.dumps(_MOCK[kind])

    async def stream_text(self, *, tier: Tier, messages: list[Message]) -> AsyncIterator[str]:
        last = messages[-1]["content"] if messages else ""
        for word in f"[mock] You asked: {last}".split(" "):
            yield word + " "
