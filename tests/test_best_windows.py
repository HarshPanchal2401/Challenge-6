"""Best outdoor / ventilation windows on synthetic, fully controlled forecasts."""

from datetime import UTC, datetime, timedelta

from clearair.air.best_windows import WindowKind, best_outdoor_windows, best_ventilation_windows
from clearair.air.models import HourlyAir

TZ = "Asia/Kolkata"  # UTC+5:30, no DST
START = datetime(2026, 11, 25, 18, 30, tzinfo=UTC)  # 00:00 IST on Nov 26
NOW = START + timedelta(hours=6, minutes=20)  # 06:20 IST


def series(pm: list[float | None], wind: float | list[float] = 3.0) -> list[HourlyAir]:
    winds = wind if isinstance(wind, list) else [wind] * len(pm)
    return [
        HourlyAir(time=START + timedelta(hours=i), pm2_5=v, wind_speed_ms=w)
        for i, (v, w) in enumerate(zip(pm, winds, strict=True))
    ]


def ist_hour(dt: datetime) -> int:
    return (dt + timedelta(hours=5, minutes=30)).hour


def test_outdoor_picks_lowest_daytime_block_per_day() -> None:
    pm = [100.0] * 72
    pm[14], pm[15] = 20.0, 22.0  # 14:00-16:00 today: cleanest
    pm[3], pm[4] = 5.0, 5.0  # 03:00 today: cleaner but night-time, so ignored
    pm[24 + 9], pm[24 + 10] = 30.0, 30.0  # 09:00 tomorrow
    windows = best_outdoor_windows(series(pm), NOW, TZ)
    assert [(ist_hour(w.start), ist_hour(w.end)) for w in windows][:2] == [(14, 16), (9, 11)]
    first = windows[0]
    assert first.kind is WindowKind.OUTDOOR
    assert first.mean_pm25 == 21.0
    assert first.level == 1  # Moderate on US PM2.5 breakpoints
    assert first.hours == 2


def test_outdoor_ignores_past_hours_and_gaps() -> None:
    pm: list[float | None] = [50.0] * 72
    pm[5] = 1.0  # 05:00 is in the past at 06:20
    pm[6] = 1.0  # current hour still counts (06:00-07:00), but 06:00 is before waking hours
    pm[10] = None  # a gap can't be part of a window
    pm[11] = 2.0
    windows = best_outdoor_windows(series(pm), NOW, TZ)
    today = windows[0]
    assert ist_hour(today.start) >= 7
    assert all(h != 10 for h in range(ist_hour(today.start), ist_hour(today.end)))


def test_outdoor_respects_horizon() -> None:
    windows = best_outdoor_windows(series([40.0] * 72), NOW, TZ, horizon_h=12)
    assert len(windows) == 1


def test_ventilate_when_outdoor_clearly_below_indoor_estimate() -> None:
    # Smoggy morning (200) then a clean, breezy afternoon (40). Indoor ~ 0.6 x 200 = 120.
    pm = [200.0] * 13 + [40.0] * 4 + [200.0] * 55
    windows = best_ventilation_windows(series(pm, wind=3.0), NOW, TZ)
    assert windows, "expected a ventilation window"
    w = windows[0]
    assert w.kind is WindowKind.VENTILATE
    assert ist_hour(w.start) == 13
    assert w.hours <= 3
    assert w.mean_pm25 == 40.0


def test_no_ventilation_in_steady_smog() -> None:
    # Outdoor 60 vs indoor estimate 36: opening windows would make it worse.
    assert best_ventilation_windows(series([60.0] * 72), NOW, TZ) == []


def test_no_ventilation_in_still_air() -> None:
    pm = [200.0] * 13 + [40.0] * 4 + [200.0] * 55
    assert best_ventilation_windows(series(pm, wind=0.5), NOW, TZ) == []


def test_ventilation_window_capped_to_cleanest_three_hours() -> None:
    pm = [200.0] * 12 + [50.0, 45.0, 30.0, 31.0, 29.0, 60.0] + [200.0] * 54
    windows = best_ventilation_windows(series(pm), NOW, TZ)
    w = windows[0]
    assert w.hours == 3
    assert ist_hour(w.start) == 14
    assert round(w.mean_pm25, 1) == 30.0
