"""Summary building: current indices, dominant pollutant, headline rules, chart window."""

from datetime import UTC, datetime, timedelta
from statistics import fmean

import pytest

from clearair.air.aqi_convert import Pollutant, naqi, nowcast, us_aqi
from clearair.air.models import Forecast, HourlyAir
from clearair.air.openmeteo import AIR_VARIABLES, WEATHER_VARIABLES, _parse_hourly
from clearair.air.summary import HeadlineKind, InsufficientDataError, build_headline, summarize
from tests.fakes import NOW, load


def fixture_forecast(city: str) -> Forecast:
    air, air_rows = _parse_hourly(load(f"aq_{city}.json"), AIR_VARIABLES)
    _, wx_rows = _parse_hourly(load(f"wx_{city}.json"), WEATHER_VARIABLES)
    hours = [
        HourlyAir(time=datetime.fromtimestamp(ts, tz=UTC), **row, **wx_rows.get(ts, {}))
        for ts, row in sorted(air_rows.items())
    ]
    return Forecast(
        latitude=air.latitude, longitude=air.longitude, timezone=air.timezone, hours=hours
    )


@pytest.fixture(scope="module")
def delhi() -> Forecast:
    return fixture_forecast("delhi")


def test_delhi_current_uses_nowcast_and_names_dominant(delhi: Forecast) -> None:
    summary = summarize(delhi, NOW, fetched_at=NOW)
    cur = summary.current
    idx = max(i for i, h in enumerate(delhi.hours) if h.time <= NOW)
    history = [delhi.hours[j].pm2_5 for j in range(idx, idx - 12, -1)]
    expected = us_aqi(Pollutant.PM25, nowcast(history) or 0)
    assert cur.us.value == expected.value
    assert cur.dominant == Pollutant.PM25
    assert cur.pm2_5 == delhi.hours[idx].pm2_5
    assert cur.us.scale == "us"
    assert cur.eu is not None and cur.eu.value == round(delhi.hours[idx].european_aqi or 0)
    pm24 = fmean(h.pm2_5 for h in delhi.hours[idx - 23 : idx + 1] if h.pm2_5 is not None)
    pm10_24 = fmean(h.pm10 for h in delhi.hours[idx - 23 : idx + 1] if h.pm10 is not None)
    expected_naqi = max(
        naqi(Pollutant.PM25, pm24), naqi(Pollutant.PM10, pm10_24), key=lambda v: (v.level, v.value)
    )
    assert cur.naqi is not None
    assert (cur.naqi.value, cur.naqi.category) == (expected_naqi.value, expected_naqi.category)


def test_chart_starts_at_current_hour_and_spans_48h(delhi: Forecast) -> None:
    summary = summarize(delhi, NOW, fetched_at=NOW)
    assert len(summary.chart) == 48
    assert summary.chart[0].time <= NOW < summary.chart[0].time + timedelta(hours=1)
    assert all(p.level is not None for p in summary.chart)


def test_windows_are_in_the_future_and_sorted(delhi: Forecast) -> None:
    summary = summarize(delhi, NOW, fetched_at=NOW)
    starts = [w.start for w in summary.windows]
    assert starts == sorted(starts)
    assert all(w.end > NOW for w in summary.windows)
    assert {w.kind for w in summary.windows} <= {"outdoor", "ventilate"}


def test_krakow_summary_builds() -> None:
    summary = summarize(fixture_forecast("krakow"), NOW, fetched_at=NOW, stale=True)
    assert summary.timezone == "Europe/Warsaw"
    assert summary.stale is True
    assert 0 <= summary.current.us.level <= 5


def test_now_outside_forecast_raises(delhi: Forecast) -> None:
    with pytest.raises(InsufficientDataError):
        summarize(delhi, NOW + timedelta(days=10), fetched_at=NOW)
    with pytest.raises(InsufficientDataError):
        summarize(delhi, NOW - timedelta(days=10), fetched_at=NOW)


# ----------------------------------------------------------------- headline --

T0 = datetime(2026, 11, 26, 0, 0, tzinfo=UTC)


def hours(
    pm: list[float], wind: list[float] | None = None, blh: float | None = None
) -> list[HourlyAir]:
    winds = wind or [3.0] * len(pm)
    return [
        HourlyAir(time=T0 + timedelta(hours=i), pm2_5=v, wind_speed_ms=w, boundary_layer_m=blh)
        for i, (v, w) in enumerate(zip(pm, winds, strict=True))
    ]


def test_headline_improving_reports_window() -> None:
    pm = [150.0] * 4 + [30.0] * 3 + [150.0] * 20  # very unhealthy now; moderate for 3 h
    h = build_headline(hours(pm), 0, now_level=4)
    assert h.kind is HeadlineKind.IMPROVING
    assert h.start == T0 + timedelta(hours=4)
    assert h.end == T0 + timedelta(hours=7)


def test_headline_improving_with_wind() -> None:
    pm = [150.0] * 4 + [30.0] * 3 + [150.0] * 20
    wind = [1.0] * 4 + [4.0] * 23
    h = build_headline(hours(pm, wind), 3, now_level=4)
    assert h.kind is HeadlineKind.IMPROVING_WIND


def test_headline_single_hour_blip_is_ignored() -> None:
    pm = [150.0] * 4 + [30.0] + [150.0] * 22
    assert build_headline(hours(pm), 0, now_level=4).kind is HeadlineKind.STEADY


def test_headline_worsening_and_stagnant() -> None:
    pm = [30.0] * 5 + [150.0] * 22
    h = build_headline(hours(pm), 0, now_level=1)
    assert h.kind is HeadlineKind.WORSENING
    assert h.start == T0 + timedelta(hours=5)
    still = build_headline(hours(pm, [0.8] * 27, blh=200.0), 0, now_level=1)
    assert still.kind is HeadlineKind.WORSENING_STAGNANT


def test_headline_steady() -> None:
    assert build_headline(hours([20.0] * 27), 0, now_level=1).kind is HeadlineKind.STEADY


def test_eu_and_us_fall_back_to_our_converters_when_open_meteo_omits_indices(
    delhi: Forecast,
) -> None:
    stripped = Forecast(
        latitude=delhi.latitude,
        longitude=delhi.longitude,
        timezone=delhi.timezone,
        hours=[
            h.model_copy(
                update={
                    "european_aqi": None,
                    "us_aqi_o3": None,
                    "us_aqi_no2": None,
                    "us_aqi_so2": None,
                    "us_aqi_co": None,
                }
            )
            for h in delhi.hours
        ],
    )
    full = summarize(delhi, NOW, fetched_at=NOW).current
    fallback = summarize(stripped, NOW, fetched_at=NOW).current
    assert fallback.eu is not None and full.eu is not None
    assert fallback.eu.value == full.eu.value  # our EEA bands reproduce Open-Meteo's value
    assert fallback.dominant in {Pollutant.PM25, Pollutant.PM10}


def test_no_pollutant_data_is_insufficient() -> None:
    empty = Forecast(
        latitude=0,
        longitude=0,
        timezone="UTC",
        hours=[
            HourlyAir(time=NOW.replace(minute=0) - timedelta(hours=i)) for i in range(3, -1, -1)
        ],
    )
    with pytest.raises(InsufficientDataError):
        summarize(empty, NOW, fetched_at=NOW)
