"""Convert pollutant concentrations to air-quality indices, using official breakpoint tables.

Scales:
- US AQI (EPA, 2024 PM revision). Source: EPA, "Technical Assistance Document for the
  Reporting of Daily Air Quality - the Air Quality Index (AQI)", Table 6 and Equation 1;
  "Final Updates to the AQI for Particulate Matter" fact sheet (Feb 2024).
  PM2.5 truncated to 0.1 µg/m³, PM10 to 1 µg/m³, index rounded to the nearest integer.
  Above AQI 500, EPA says to extrapolate with Equation 1 on the top (301-500) segment.
- European AQI (EEA bands revised 2024, as implemented by Open-Meteo): hourly
  concentrations, index interpolated between band edges (0-20-40-60-80-100).
  Source: https://open-meteo.com/en/docs/air-quality-api
- India NAQI (CPCB, 2014), 24-hour PM2.5 / PM10. Source: Government of India, IES
  Arthapedia, "National Air Quality Index" (breakpoints and worked examples).
  CPCB publishes no upper concentration for "Severe", so values above the top
  breakpoint are reported as an open-ended "401+".

All functions are pure and deterministic. Category keys are shared with i18n
(`aqi.<scale>.<key>`); `level` (0-5) drives colour and icon on every scale.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from enum import StrEnum


class Scale(StrEnum):
    US = "us"
    EU = "eu"
    NAQI = "in"


class Pollutant(StrEnum):
    PM25 = "pm2_5"
    PM10 = "pm10"
    O3 = "o3"
    NO2 = "no2"
    SO2 = "so2"
    CO = "co"


CATEGORIES: dict[Scale, tuple[str, ...]] = {
    Scale.US: ("good", "moderate", "usg", "unhealthy", "very_unhealthy", "hazardous"),
    Scale.EU: ("good", "fair", "moderate", "poor", "very_poor", "extremely_poor"),
    Scale.NAQI: ("good", "satisfactory", "moderate", "poor", "very_poor", "severe"),
}

# Upper index bound of levels 0-4; anything above the last bound is level 5.
_LEVEL_UPPER: dict[Scale, tuple[int, ...]] = {
    Scale.US: (50, 100, 150, 200, 300),
    Scale.EU: (20, 40, 60, 80, 100),
    Scale.NAQI: (50, 100, 200, 300, 400),
}


@dataclass(frozen=True, slots=True)
class Segment:
    c_lo: float
    c_hi: float
    i_lo: int
    i_hi: int

    def index(self, c: Decimal) -> Decimal:
        """EPA Equation 1 (also used by CPCB): linear interpolation within the segment."""
        lo, hi = Decimal(str(self.c_lo)), Decimal(str(self.c_hi))
        return (Decimal(self.i_hi - self.i_lo) / (hi - lo)) * (c - lo) + self.i_lo


@dataclass(frozen=True, slots=True)
class AqiValue:
    scale: Scale
    value: int
    level: int  # 0 (best) .. 5 (worst)
    open_ended: bool = False  # True means "at least `value`" (beyond the published table)

    @property
    def category(self) -> str:
        return CATEGORIES[self.scale][self.level]

    @property
    def display(self) -> str:
        return f"{self.value}+" if self.open_ended else str(self.value)


# -------------------------------------------------------------------- tables --

US_TABLES: dict[Pollutant, tuple[Segment, ...]] = {
    Pollutant.PM25: (
        Segment(0.0, 9.0, 0, 50),
        Segment(9.1, 35.4, 51, 100),
        Segment(35.5, 55.4, 101, 150),
        Segment(55.5, 125.4, 151, 200),
        Segment(125.5, 225.4, 201, 300),
        Segment(225.5, 325.4, 301, 500),
    ),
    Pollutant.PM10: (
        Segment(0, 54, 0, 50),
        Segment(55, 154, 51, 100),
        Segment(155, 254, 101, 150),
        Segment(255, 354, 151, 200),
        Segment(355, 424, 201, 300),
        Segment(425, 604, 301, 500),
    ),
}
_US_TRUNCATE = {Pollutant.PM25: Decimal("0.1"), Pollutant.PM10: Decimal("1")}

# EEA (2024) band edges in µg/m³ for hourly concentrations, index edges 0/20/40/60/80/100.
EU_BAND_EDGES: dict[Pollutant, tuple[float, ...]] = {
    Pollutant.PM25: (0, 5, 15, 50, 90, 140),
    Pollutant.PM10: (0, 15, 45, 120, 195, 270),
    Pollutant.NO2: (0, 10, 25, 60, 100, 150),
    Pollutant.O3: (0, 60, 100, 120, 160, 180),
    Pollutant.SO2: (0, 20, 40, 125, 190, 275),
}

NAQI_TABLES: dict[Pollutant, tuple[Segment, ...]] = {
    Pollutant.PM25: (
        Segment(0, 30, 0, 50),
        Segment(31, 60, 51, 100),
        Segment(61, 90, 101, 200),
        Segment(91, 120, 201, 300),
        Segment(121, 250, 301, 400),
    ),
    Pollutant.PM10: (
        Segment(0, 50, 0, 50),
        Segment(51, 100, 51, 100),
        Segment(101, 250, 101, 200),
        Segment(251, 350, 201, 300),
        Segment(351, 430, 301, 400),
    ),
}


# ------------------------------------------------------------------- helpers --


def _round_half_up(x: Decimal) -> int:
    return int(x.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _dec(c: float) -> Decimal:
    # str() avoids binary float artefacts (e.g. 35.4 -> 35.39999...).
    return Decimal(str(max(c, 0.0)))


def level_for(scale: Scale, value: float) -> int:
    for level, upper in enumerate(_LEVEL_UPPER[scale]):
        if value <= upper:
            return level
    return 5


def from_index(scale: Scale, value: float) -> AqiValue:
    """Wrap an index value computed elsewhere (e.g. by Open-Meteo) with its category."""
    v = max(round(value), 0)
    return AqiValue(scale, v, level_for(scale, v))


# ---------------------------------------------------------------- converters --


def us_aqi(pollutant: Pollutant, concentration: float) -> AqiValue:
    """US AQI sub-index for PM2.5 or PM10 (µg/m³)."""
    table = US_TABLES[pollutant]
    c = _dec(concentration).quantize(_US_TRUNCATE[pollutant], rounding=ROUND_DOWN)
    segment = next((s for s in table if c <= Decimal(str(s.c_hi))), table[-1])
    # Values above the table extrapolate on the top segment (EPA TAD, Table 6 note 4).
    value = _round_half_up(segment.index(c))
    return AqiValue(Scale.US, value, level_for(Scale.US, value))


def eu_aqi(pollutant: Pollutant, concentration: float) -> AqiValue:
    """European AQI sub-index (hourly concentration in µg/m³), 0-100, open-ended above."""
    edges = EU_BAND_EDGES[pollutant]
    c = _dec(concentration)
    if c > Decimal(str(edges[-1])):
        return AqiValue(Scale.EU, 100, 5, open_ended=True)
    for band in range(len(edges) - 1):
        lo, hi = Decimal(str(edges[band])), Decimal(str(edges[band + 1]))
        if c <= hi:
            value = _round_half_up(Decimal(20 * band) + 20 * (c - lo) / (hi - lo))
            return AqiValue(Scale.EU, value, band)
    raise AssertionError("unreachable")  # pragma: no cover


def naqi(pollutant: Pollutant, concentration_24h: float) -> AqiValue:
    """India NAQI sub-index for 24-hour mean PM2.5 or PM10 (µg/m³).

    Concentrations are rounded to whole µg/m³ first. CPCB tables use integer breakpoints
    (e.g. 30 | 31) without stating a rule for values in between; rounding is our assumption.
    """
    table = NAQI_TABLES[pollutant]
    c = Decimal(_round_half_up(_dec(concentration_24h)))
    if c > Decimal(str(table[-1].c_hi)):
        return AqiValue(Scale.NAQI, 401, 5, open_ended=True)
    segment = next(s for s in table if c <= Decimal(str(s.c_hi)))
    value = _round_half_up(segment.index(c))
    return AqiValue(Scale.NAQI, value, level_for(Scale.NAQI, value))


def us_level_for_pm25(concentration: float) -> int:
    """Category level (0-5) of an hourly PM2.5 concentration on the US breakpoints."""
    return us_aqi(Pollutant.PM25, concentration).level


# ------------------------------------------------------------------- NowCast --

NOWCAST_HOURS = 12
NOWCAST_MIN_WEIGHT = 0.5


def nowcast(hourly: Sequence[float | None]) -> float | None:
    """EPA PM NowCast. `hourly[0]` is the current hour, `hourly[1]` one hour ago, ...

    Uses up to 12 hours. Returns None unless at least 2 of the 3 most recent hours are
    valid (EPA TAD, "How the NowCast is calculated").
    """
    window = list(hourly[:NOWCAST_HOURS])
    if sum(v is not None for v in window[:3]) < 2:
        return None
    valid = [v for v in window if v is not None]
    c_max, c_min = max(valid), min(valid)
    if c_max <= 0:
        return 0.0
    weight = max(1 - (c_max - c_min) / c_max, NOWCAST_MIN_WEIGHT)
    num = sum(v * weight**age for age, v in enumerate(window) if v is not None)
    den = sum(weight**age for age, v in enumerate(window) if v is not None)
    return num / den
