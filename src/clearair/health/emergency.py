"""Location-aware emergency numbers and practical local response guidance."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class EmergencyNumber:
    number: str
    label: str


@dataclass(frozen=True, slots=True)
class EmergencyGuide:
    region: str
    numbers: tuple[EmergencyNumber, ...]
    solutions: tuple[str, ...]


_GUIDES: dict[str, EmergencyGuide] = {
    "IN": EmergencyGuide(
        region="India",
        numbers=(
            EmergencyNumber("112", "National Emergency (Police / Fire / Medical)"),
            EmergencyNumber("108", "Emergency Ambulance"),
            EmergencyNumber("102", "Maternal & Child Ambulance"),
            EmergencyNumber("101", "Fire & Smoke Emergency"),
        ),
        solutions=(
            "Move immediately into the cleanest closed room away from road traffic, chulha/biomass, or waste-burning smoke.",
            "Keep rescue inhalers (asthma/COPD) handy and wear a well-fitted N95/KN95 if travelling to care.",
            "If breathing difficulty persists, go to the nearest PHC, CHC, Civil Hospital, or emergency ward.",
            "During severe smog or GRAP alerts, follow CPCB/SAFAR advisories and stop all outdoor exertion.",
        ),
    ),
    "US": EmergencyGuide(
        region="United States",
        numbers=(
            EmergencyNumber("911", "Emergency (Medical / Fire / Police)"),
            EmergencyNumber("1-800-222-1222", "Poison Control (CO / Smoke)"),
        ),
        solutions=(
            "Move indoors to filtered air (HEPA or MERV-13 HVAC on recirculate) and avoid all outdoor exertion.",
            "Use prescribed rescue inhalers and seek nearest ER or urgent care if symptoms do not ease quickly.",
        ),
    ),
    "CA": EmergencyGuide(
        region="Canada",
        numbers=(EmergencyNumber("911", "Emergency (Medical / Fire / Police)"),),
        solutions=(
            "Move indoors to filtered air and keep rescue medication accessible.",
            "Seek nearest hospital emergency care immediately if chest pain or severe breathlessness occurs.",
        ),
    ),
    "GB": EmergencyGuide(
        region="United Kingdom",
        numbers=(
            EmergencyNumber("999", "Emergency Services"),
            EmergencyNumber("111", "NHS Urgent Medical Advice"),
        ),
        solutions=(
            "Stay indoors with windows shut and keep reliever inhalers accessible.",
            "Call 999 for severe breathlessness/chest pain, or 111 for urgent respiratory advice.",
        ),
    ),
    "PL": EmergencyGuide(
        region="Poland",
        numbers=(
            EmergencyNumber("112", "European Emergency"),
            EmergencyNumber("999", "Medical Ambulance"),
        ),
        solutions=(
            "Move into a closed room with air filtration and avoid coal/wood stove smoke indoors.",
            "Contact 112 or 999 immediately for severe breathlessness or carbon monoxide symptoms.",
        ),
    ),
}

_EU_COUNTRIES = frozenset({"AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR", "HU", "IE", "IT", "LV", "LT", "LU", "MT", "NL", "PT", "RO", "SK", "SI", "ES", "SE"})


def emergency_guide(country_code: str | None, region_label: str | None = None) -> EmergencyGuide:
    """Return country-appropriate emergency numbers and immediate local actions."""
    cc = (country_code or "").strip().upper()
    if cc in _GUIDES:
        g = _GUIDES[cc]
        return EmergencyGuide(region=region_label or g.region, numbers=g.numbers, solutions=g.solutions)
    if cc in _EU_COUNTRIES:
        return EmergencyGuide(
            region=region_label or "Europe",
            numbers=(EmergencyNumber("112", "European Emergency (Medical / Fire / Police)"),),
            solutions=(
                "Move to clean filtered indoor air, use prescribed rescue medication, and call 112 for emergencies.",
            ),
        )
    return EmergencyGuide(
        region=region_label or "Your area",
        numbers=(
            EmergencyNumber("112", "International Mobile Emergency"),
            EmergencyNumber("911", "Emergency (North America / Americas)"),
            EmergencyNumber("999", "Emergency (UK / Commonwealth)"),
        ),
        solutions=(
            "Move immediately to the cleanest closed room away from smoke and traffic.",
            "Keep rescue inhalers accessible and seek the nearest hospital emergency ward if symptoms worsen.",
        ),
    )
