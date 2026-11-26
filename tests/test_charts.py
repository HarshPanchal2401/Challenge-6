"""PM2.5 chart geometry: scales, labels, windows, table rows."""

import json
from itertools import pairwise

import pytest

from clearair.air.summary import AirSummary, summarize
from clearair.i18n import translator
from clearair.i18n.formatting import Formatter
from clearair.ui.charts import MIN_Y_LABEL_GAP_PCT, PmChart, _nice_max, build_pm_chart
from tests.fakes import NOW
from tests.test_summary import fixture_forecast

FMT = Formatter("en", translator("en"))


@pytest.fixture(scope="module")
def delhi_summary() -> AirSummary:
    return summarize(fixture_forecast("delhi"), NOW, fetched_at=NOW)


@pytest.fixture(scope="module")
def delhi_chart(delhi_summary: AirSummary) -> PmChart:
    chart = build_pm_chart(delhi_summary, FMT)
    assert chart is not None
    return chart


def test_nice_max_has_headroom_and_floor() -> None:
    assert _nice_max(10) == 50  # floor of 40 -> next nice step
    assert _nice_max(230) == 300
    assert _nice_max(2000) == 2250


def test_y_ticks_are_category_boundaries_below_the_top(delhi_chart: PmChart) -> None:
    labels = [t.value_label for t in delhi_chart.y_ticks]
    assert labels == ["9", "35", "55", "125", "225"][: len(labels)]
    assert all(0 <= t.top_pct <= 100 for t in delhi_chart.y_ticks)


def test_crowded_y_labels_are_suppressed_but_gridlines_kept(delhi_chart: PmChart) -> None:
    shown = [100.0] + [t.top_pct for t in delhi_chart.y_ticks if t.show_value]
    gaps = [a - b for a, b in pairwise(shown)]
    assert all(g >= MIN_Y_LABEL_GAP_PCT for g in gaps)
    assert any(not t.show_value for t in delhi_chart.y_ticks)  # "9" next to "0" on a high-peak day
    assert len(delhi_chart.y_ticks) >= 4


def test_x_ticks_every_six_hours_with_day_markers(delhi_chart: PmChart) -> None:
    assert any(t.is_day for t in delhi_chart.x_ticks)
    assert {t.label for t in delhi_chart.x_ticks if t.is_day} <= {"tomorrow", "Saturday"}
    assert all(t.minor == (t.label in {"6 AM", "6 PM"}) for t in delhi_chart.x_ticks)


def test_now_and_peak_labels(delhi_chart: PmChart, delhi_summary: AirSummary) -> None:
    assert delhi_chart.now_left_pct == 0
    assert delhi_chart.now_label == FMT.number(delhi_summary.chart[0].pm2_5 or 0)
    assert delhi_chart.peak_label is not None  # Delhi peaks far above the current hour


def test_window_shades_and_table(delhi_chart: PmChart, delhi_summary: AirSummary) -> None:
    # Windows starting at or after the chart's last hour have no width to shade.
    chart_end = delhi_summary.chart[-1].time
    visible = [w for w in delhi_summary.windows if w.end > NOW and w.start < chart_end]
    assert len(delhi_chart.shades) == len(visible)
    for shade in delhi_chart.shades:
        assert 0 <= shade.left_pct <= 100 and shade.width_pct > 0
    points = json.loads(delhi_chart.points_json)
    assert len(points) == len(delhi_chart.rows) == 48
    assert {"t", "v", "c"} == points[0].keys()


def test_chart_needs_two_points(delhi_summary: AirSummary) -> None:
    empty = delhi_summary.model_copy(
        update={"chart": [p.model_copy(update={"pm2_5": None}) for p in delhi_summary.chart]}
    )
    assert build_pm_chart(empty, FMT) is None
