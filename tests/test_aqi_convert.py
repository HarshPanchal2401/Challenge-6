"""AQI conversion vs official worked examples, every breakpoint, and Open-Meteo's own values."""

from statistics import fmean

import pytest

from clearair.air.aqi_convert import (
    CATEGORIES,
    Pollutant,
    Scale,
    eu_aqi,
    from_index,
    level_for,
    naqi,
    nowcast,
    us_aqi,
    us_level_for_pm25,
)
from tests.fakes import load

P25, P10 = Pollutant.PM25, Pollutant.PM10

# ------------------------------------------------------------------ US (EPA) --


def test_epa_worked_example_pm25() -> None:
    """EPA TAD (2024), 'How to handle values from multiple pollutants': PM2.5 35.9 -> 102."""
    assert us_aqi(P25, 35.9).value == 102


@pytest.mark.parametrize(
    ("concentration", "expected", "category"),
    [
        (0.0, 0, "good"),
        (9.0, 50, "good"),
        (9.1, 51, "moderate"),
        (35.4, 100, "moderate"),
        (35.5, 101, "usg"),
        (55.4, 150, "usg"),
        (55.5, 151, "unhealthy"),
        (125.4, 200, "unhealthy"),
        (125.5, 201, "very_unhealthy"),
        (225.4, 300, "very_unhealthy"),
        (225.5, 301, "hazardous"),
        (325.4, 500, "hazardous"),
    ],
)
def test_us_pm25_2024_breakpoints(concentration: float, expected: int, category: str) -> None:
    result = us_aqi(P25, concentration)
    assert (result.value, result.category) == (expected, category)


def test_us_pm25_truncates_to_one_decimal() -> None:
    # 9.09 truncates to 9.0 (Good, 50), not 9.1 (Moderate).
    assert us_aqi(P25, 9.09).value == 50
    assert us_aqi(P25, 35.49).value == 100


def test_us_above_500_extrapolates_on_top_segment() -> None:
    """EPA TAD Table 6 note 4: values above 500 use Equation 1 with 325.4 as AQI 500."""
    assert us_aqi(P25, 425.4).value == 699
    assert us_aqi(P25, 425.4).category == "hazardous"


@pytest.mark.parametrize(
    ("concentration", "expected"),
    [(54, 50), (54.9, 50), (55, 51), (154, 100), (155, 101), (354, 200), (424, 300), (604, 500)],
)
def test_us_pm10_breakpoints(concentration: float, expected: int) -> None:
    assert us_aqi(P10, concentration).value == expected


def test_negative_concentrations_clip_to_zero() -> None:
    assert us_aqi(P25, -3).value == 0
    assert eu_aqi(P25, -3).value == 0


def test_hourly_level_helper() -> None:
    assert [us_level_for_pm25(c) for c in (5, 20, 40, 80, 150, 300)] == [0, 1, 2, 3, 4, 5]


# ------------------------------------------------------------------- NowCast --


def test_nowcast_of_steady_air_is_the_mean() -> None:
    assert nowcast([20.0] * 12) == pytest.approx(20.0)


def test_nowcast_weights_recent_hours_when_air_changes_fast() -> None:
    # min/max = 10/100 -> weight clamps to 0.5 (approximately a 3-hour average).
    values = [100.0] + [10.0] * 11
    weights = [0.5**age for age in range(12)]
    expected = sum(v * w for v, w in zip(values, weights, strict=True)) / sum(weights)
    assert nowcast(values) == pytest.approx(expected)
    assert nowcast(values) == pytest.approx(55.0, abs=0.1)


def test_nowcast_uses_weight_factor_above_half() -> None:
    values = [40.0, 30.0] + [32.0] * 10  # weight = 1 - (40-30)/40 = 0.75
    weights = [0.75**age for age in range(12)]
    expected = sum(v * w for v, w in zip(values, weights, strict=True)) / sum(weights)
    assert nowcast(values) == pytest.approx(expected)


def test_nowcast_needs_two_of_last_three_hours() -> None:
    assert nowcast([None, None, 10.0, 10.0]) is None
    # Current hour missing but 2 of 3 valid: missing hours are skipped, ages are kept.
    w = 1 - (12 - 10) / 12
    assert nowcast([None, 10.0, 12.0]) == pytest.approx((10 * w + 12 * w**2) / (w + w**2))
    assert nowcast([0.0, 0.0, 0.0]) == 0.0


# ------------------------------------------------------------------------ EU --


@pytest.mark.parametrize(
    ("pollutant", "concentration", "expected", "category"),
    [
        (P25, 5, 20, "good"),
        (P25, 15, 40, "fair"),
        (P25, 44.6, 57, "moderate"),
        (P25, 90, 80, "poor"),
        (P25, 140, 100, "very_poor"),
        (Pollutant.O3, 127, 64, "poor"),  # 63.5 rounds half up
        (Pollutant.NO2, 30.9, 43, "moderate"),
    ],
)
def test_eu_bands(pollutant: Pollutant, concentration: float, expected: int, category: str) -> None:
    result = eu_aqi(pollutant, concentration)
    assert (result.value, result.category) == (expected, category)


def test_eu_above_top_band_is_open_ended() -> None:
    result = eu_aqi(P25, 253.3)
    assert (result.display, result.category, result.open_ended) == ("100+", "extremely_poor", True)


# --------------------------------------------------------------- India NAQI --


@pytest.mark.parametrize(
    ("concentration", "expected"),
    # IES Arthapedia worked examples: 31 -> 51, 45 -> 75, 60 -> 100, 150 -> 323.
    [
        (0, 0),
        (30, 50),
        (31, 51),
        (45, 75),
        (60, 100),
        (61, 101),
        (90, 200),
        (120, 300),
        (150, 323),
        (250, 400),
    ],
)
def test_naqi_pm25(concentration: float, expected: int) -> None:
    assert naqi(P25, concentration).value == expected


def test_naqi_categories_and_severe_is_open_ended() -> None:
    assert naqi(P25, 75).category == "moderate"
    assert naqi(P25, 200).category == "very_poor"
    severe = naqi(P25, 251)
    assert (severe.display, severe.category, severe.open_ended) == ("401+", "severe", True)


def test_naqi_rounds_concentration_between_integer_breakpoints() -> None:
    assert naqi(P25, 30.4).value == 50
    assert naqi(P25, 30.6).value == 51


@pytest.mark.parametrize(
    ("concentration", "expected"),
    [(50, 50), (51, 51), (100, 100), (250, 200), (350, 300), (430, 400)],
)
def test_naqi_pm10(concentration: float, expected: int) -> None:
    assert naqi(P10, concentration).value == expected
    assert naqi(P10, 431).display == "401+"


# ---------------------------------------------------------------- categories --


def test_level_for_index_values() -> None:
    assert [level_for(Scale.US, v) for v in (50, 51, 150, 151, 300, 301)] == [0, 1, 2, 3, 4, 5]
    assert [level_for(Scale.EU, v) for v in (20, 21, 100, 101)] == [0, 1, 4, 5]
    assert [level_for(Scale.NAQI, v) for v in (100, 101, 400, 401)] == [1, 2, 4, 5]
    assert from_index(Scale.US, 198.4).value == 198
    assert all(len(keys) == 6 for keys in CATEGORIES.values())


# ------------------------------------------- cross-check with Open-Meteo data --

EU_INPUTS = (
    (P25, "pm2_5"),
    (P10, "pm10"),
    (Pollutant.NO2, "nitrogen_dioxide"),
    (Pollutant.O3, "ozone"),
    (Pollutant.SO2, "sulphur_dioxide"),
)


@pytest.mark.parametrize("city", ["delhi", "krakow"])
def test_eu_matches_open_meteo_exactly(city: str) -> None:
    """Our EEA-band implementation reproduces Open-Meteo's european_aqi for every hour <= 100."""
    hourly = load(f"aq_{city}.json")["hourly"]
    compared = 0
    for i, reported in enumerate(hourly["european_aqi"]):
        if reported is None or reported > 100:
            continue
        ours = max(
            eu_aqi(p, hourly[key][i]).value for p, key in EU_INPUTS if hourly[key][i] is not None
        )
        assert ours == reported, f"hour {i}"
        compared += 1
    assert compared >= 40


@pytest.mark.parametrize("city", ["delhi", "krakow"])
def test_us_pm25_matches_open_meteo_24h_subindex(city: str) -> None:
    """Open-Meteo's us_aqi_pm2_5 uses the preceding 24 h mean; we agree within rounding (±1).

    Delhi's 24 h means (~100-150 µg/m³) fall where the 2012 and 2024 tables differ by ~30
    points, so this also confirms both sides use the 2024 EPA breakpoints.
    """
    hourly = load(f"aq_{city}.json")["hourly"]
    for i in range(24, len(hourly["time"])):
        mean = fmean(hourly["pm2_5"][i - 24 : i])
        assert abs(us_aqi(P25, mean).value - hourly["us_aqi_pm2_5"][i]) <= 1, f"hour {i}"
