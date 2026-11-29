"""Deterministic reference cost savings for commute and appliance swaps.

Clearly separated from emission/exposure calculations and always marked as indicative
reference ranges using regional benchmark rates (INR for India, USD elsewhere).
"""

from clearair.impact.models import Range

# Indicative per-km operating cost (fuel/energy + variable cost) vs public transit fare.
# Ranges reflect vehicle efficiency and urban fare variation.
_COST_PER_KM_INR: dict[str, tuple[float, float]] = {
    "car_petrol": (7.5, 11.5),
    "car_diesel": (6.5, 9.5),
    "car_cng": (3.8, 5.5),
    "car_ev": (1.5, 2.5),
    "two_wheeler": (2.2, 3.5),
    "auto_rickshaw": (10.0, 15.0),
    "bus": (1.2, 2.2),
    "metro": (1.8, 3.0),
    "walk": (0.0, 0.0),
    "cycle": (0.0, 0.0),
}

_COST_PER_KM_USD: dict[str, tuple[float, float]] = {
    "car_petrol": (0.12, 0.20),
    "car_diesel": (0.11, 0.18),
    "car_cng": (0.08, 0.14),
    "car_ev": (0.04, 0.08),
    "two_wheeler": (0.04, 0.08),
    "auto_rickshaw": (0.15, 0.25),
    "bus": (0.05, 0.10),
    "metro": (0.06, 0.12),
    "walk": (0.0, 0.0),
    "cycle": (0.0, 0.0),
}


def commute_cost_delta(
    from_mode: str, to_mode: str, km_total: float, country_code: str | None
) -> tuple[Range, str] | None:
    """Estimated monetary saving (positive = money saved) over `km_total` in INR or USD."""
    if km_total <= 0:
        return None
    is_in = (country_code or "").upper() == "IN"
    table = _COST_PER_KM_INR if is_in else _COST_PER_KM_USD
    currency = "INR" if is_in else "USD"
    a, b = table.get(from_mode), table.get(to_mode)
    if a is None or b is None:
        return None
    low = (a[0] - b[1]) * km_total
    high = (a[1] - b[0]) * km_total
    digits = 0 if is_in else 2
    return Range.of(low, high, digits=digits), currency
