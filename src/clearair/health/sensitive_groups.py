"""Who in the household is more sensitive to particle pollution, and what applies to them.

EPA Table 4 (particle pollution): people with heart or lung disease, older adults, and
children including teenagers. EPA also recommends treating pregnant people as at-risk during
smoke events; we include pregnancy throughout winter smog. Allergies are not an EPA PM
sensitive group, so they don't trigger the extra precautions here.
"""

from dataclasses import dataclass
from enum import StrEnum

from clearair.health.aqi_bands import band
from clearair.profile import Condition, Profile


class Group(StrEnum):
    LUNG = "lung"  # asthma or COPD
    HEART = "heart"
    PREGNANCY = "pregnancy"
    CHILDREN = "children"
    OLDER_ADULTS = "older_adults"


# Most to least sensitive, for choosing whom the personalised line speaks to.
PRIORITY = (Group.LUNG, Group.HEART, Group.PREGNANCY, Group.CHILDREN, Group.OLDER_ADULTS)


def groups_in(profile: Profile) -> list[Group]:
    h = profile.household
    present = set()
    if {Condition.ASTHMA, Condition.COPD} & set(h.conditions):
        present.add(Group.LUNG)
    if Condition.HEART_DISEASE in h.conditions:
        present.add(Group.HEART)
    if Condition.PREGNANCY in h.conditions:
        present.add(Group.PREGNANCY)
    if h.children:
        present.add(Group.CHILDREN)
    if h.elderly:
        present.add(Group.OLDER_ADULTS)
    return [g for g in PRIORITY if g in present]


@dataclass(frozen=True, slots=True)
class PersonalGuidance:
    group: Group
    keys: tuple[str, ...]  # message keys to show, in order


def personal_guidance(profile: Profile, level: int) -> PersonalGuidance | None:
    """Guidance for the most sensitive household member at this AQI level (None if not needed)."""
    groups = groups_in(profile)
    b = band(level)
    if not groups or b.sensitive is None:
        return None
    group = groups[0]
    keys = [b.sensitive]
    if group is Group.LUNG and b.asthma:
        keys.append(b.asthma)
    if group is Group.HEART and b.heart:
        keys.append(b.heart)
    return PersonalGuidance(group, tuple(keys))
