"""Health bands, sensitive groups, quick answers and purifier sizing."""

from datetime import UTC, datetime, timedelta

import pytest

from clearair.air.summary import AirSummary
from clearair.health.aqi_bands import BANDS, WHO_2021, WHO_PM25_24H, band, llm_context
from clearair.health.quick_answers import (
    Answer,
    all_answers,
    kids_outdoor_play,
    mask_needed,
    safe_to_ventilate,
)
from clearair.health.sensitive_groups import Group, groups_in, personal_guidance
from clearair.i18n import load_messages
from clearair.impact.purifier import (
    M3H_PER_CFM,
    air_changes_per_hour,
    is_adequate,
    purifier_sizing,
)
from clearair.profile import Condition, Household, Profile

MESSAGES = load_messages("en")


def test_every_band_message_key_exists() -> None:
    assert [b.level for b in BANDS] == [0, 1, 2, 3, 4, 5]
    for b in BANDS:
        for key in (b.everyone, b.sensitive, b.asthma, b.heart):
            assert key is None or key in MESSAGES, key


def test_band_rules_follow_epa_structure() -> None:
    assert band(0).sensitive is None and band(0).everyone
    assert band(1).everyone is None and band(1).sensitive  # Moderate: unusually sensitive only
    assert band(2).everyone is None and band(2).asthma  # USG: sensitive groups only
    assert all(band(lv).everyone for lv in (3, 4, 5))
    assert band(-1).level == 0 and band(9).level == 5
    assert len(llm_context()) == 6


def test_who_2021_values() -> None:
    values = {(g.pollutant, g.averaging): g.value for g in WHO_2021}
    assert values[("pm2_5", "24h")] == WHO_PM25_24H == 15
    assert values[("pm2_5", "annual")] == 5
    assert values[("pm10", "24h")] == 45


def test_sensitive_groups_are_ordered_by_priority() -> None:
    profile = Profile(
        household=Household(
            children=2, elderly=1, conditions=[Condition.HEART_DISEASE, Condition.ASTHMA]
        )
    )
    assert groups_in(profile) == [Group.LUNG, Group.HEART, Group.CHILDREN, Group.OLDER_ADULTS]
    assert groups_in(Profile(household=Household(conditions=[Condition.ALLERGIES]))) == []


def test_personal_guidance() -> None:
    asthma = Profile(household=Household(conditions=[Condition.ASTHMA]))
    g = personal_guidance(asthma, 3)
    assert g is not None and g.group is Group.LUNG
    assert g.keys == ("health.band.3.sensitive", "health.asthma_plan")
    heart = personal_guidance(Profile(household=Household(conditions=[Condition.HEART_DISEASE])), 4)
    assert heart is not None and heart.keys[-1] == "health.heart_symptoms"
    assert personal_guidance(asthma, 0) is None  # Good air: nothing extra to say
    assert personal_guidance(Profile(), 4) is None  # no sensitive members


@pytest.mark.parametrize(
    ("level", "sensitive", "expected"),
    [
        (0, True, Answer.NO),
        (1, True, Answer.NO),
        (2, False, Answer.LIMITED),
        (2, True, Answer.YES),
        (3, False, Answer.YES),
    ],
)
def test_mask_rule(level: int, sensitive: bool, expected: Answer) -> None:
    assert mask_needed(level, sensitive).answer is expected


@pytest.mark.parametrize(
    ("level", "expected"),
    [(0, Answer.YES), (1, Answer.YES), (2, Answer.LIMITED), (3, Answer.NO), (5, Answer.NO)],
)
def test_kids_play_rule(level: int, expected: Answer) -> None:
    assert kids_outdoor_play(level).answer is expected


T = datetime(2026, 11, 26, 9, 0, tzinfo=UTC)


def summary_with(level: int, vent: list[tuple[int, int]]) -> AirSummary:
    windows = [
        {
            "kind": "ventilate",
            "start": T + timedelta(hours=a),
            "end": T + timedelta(hours=b),
            "mean_pm2_5": 20,
            "level": 1,
        }
        for a, b in vent
    ]
    reading = {"scale": "us", "value": 50 * level, "level": level, "category": "x", "display": "x"}
    return AirSummary.model_validate(
        {
            "latitude": 0,
            "longitude": 0,
            "timezone": "UTC",
            "current": {
                "time": T,
                "us": reading,
                "eu": None,
                "naqi": None,
                "dominant": "pm2_5",
                "pm2_5": 1,
                "pm2_5_nowcast": 1,
                "temperature_c": None,
                "wind_speed_ms": None,
            },
            "headline": {"kind": "steady", "level": level},
            "windows": windows,
            "chart": [],
            "fetched_at": T,
        }
    )


def test_ventilate_rule() -> None:
    assert (
        safe_to_ventilate(summary_with(3, [(0, 2)]), T + timedelta(minutes=30)).answer is Answer.YES
    )
    later = safe_to_ventilate(summary_with(3, [(5, 7)]), T)
    assert later.answer is Answer.NO and later.reason == "quick.ventilate.later"
    assert later.params["start"] == T + timedelta(hours=5)
    assert safe_to_ventilate(summary_with(3, []), T).reason == "quick.ventilate.no"
    assert safe_to_ventilate(summary_with(0, []), T).answer is Answer.YES
    answers = all_answers(summary_with(3, []), T, sensitive_household=False)
    assert [a.question for a in answers] == ["mask", "ventilate", "kids_play"]
    for a in answers:
        assert a.reason in MESSAGES


def test_purifier_sizing() -> None:
    size = purifier_sizing(12, 2.5, 5)  # 12 m² bedroom
    assert size.volume_m3 == 30.0
    assert size.cadr_m3h == 150
    assert size.cadr_cfm == round(150 / M3H_PER_CFM) == 88
    assert air_changes_per_hour(150, 12, 2.5) == 5.0
    assert is_adequate(120, 12, 2.5) and not is_adequate(100, 12, 2.5)
    with pytest.raises(ValueError):
        purifier_sizing(0)
    with pytest.raises(ValueError):
        air_changes_per_hour(100, 10, 0)


def test_aham_two_thirds_rule_equals_five_ach() -> None:
    """AHAM: CADR(cfm) >= 2/3 x area(ft²) with an 8 ft ceiling is 5 air changes per hour."""
    area_ft2 = 150
    area_m2 = area_ft2 * 0.3048**2
    size = purifier_sizing(area_m2, ceiling_m=8 * 0.3048, target_ach=5)
    assert size.cadr_cfm == pytest.approx(area_ft2 * 2 / 3, abs=1)
