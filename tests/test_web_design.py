"""Web redesign: Today's short answers and bars, the what-if calculator, the weekly tracker."""

from datetime import date, timedelta

from fastapi.testclient import TestClient

from clearair.air.summary import summarize
from clearair.i18n import translator
from clearair.i18n.formatting import Formatter
from clearair.impact.scenarios import context_for
from clearair.impact.tracker import week
from clearair.profile import Profile
from clearair.ui import today as today_view
from clearair.ui import whatif
from tests.fakes import DELHI, NOW
from tests.test_air_routes import set_location
from tests.test_impact import FULL_PROFILE
from tests.test_summary import fixture_forecast

t = translator("en")
fmt = Formatter("en", t)


def _summary():  # type: ignore[no-untyped-def]
    return summarize(fixture_forecast("delhi"), NOW, fetched_at=NOW)


def test_today_view_answers_come_from_live_levels() -> None:
    summary = _summary()
    view = today_view.build(summary, NOW, False, t, fmt)
    assert view.level == summary.current.us.level
    assert [q.question for q in view.quick] == ["Go outside?", "Open windows?", "Wear a mask?"]
    assert all(q.answer and "{" not in q.answer for q in view.quick)
    assert len(view.bars) == today_view.BAR_HOURS and len(view.ticks) <= 4
    assert all(4 <= b.height <= 100 for b in view.bars)
    assert any(b.best for b in view.bars) == bool(
        [w for w in summary.windows if w.kind == "outdoor" and w.start < view_end(summary)]
    )
    if view.level >= 3:
        assert view.quick[2].answer == "Yes, an N95"


def view_end(summary):  # type: ignore[no-untyped-def]
    return summary.chart[today_view.BAR_HOURS - 1].time


def test_whatif_uses_saved_commute_or_a_labelled_example() -> None:
    summary = _summary()
    forecast = fixture_forecast("delhi")
    mine = context_for(Profile.model_validate(FULL_PROFILE), forecast, summary, "IN")
    example = context_for(Profile(), forecast, summary, "IN")
    a, b = whatif.build(mine), whatif.build(example)
    assert a is not None and b is not None
    assert b.example and b.km_one_way == whatif.EXAMPLE_KM and b.mode == "car_petrol"
    assert 0 < b.co2_low_day <= b.co2_high_day and b.km_day == 2 * whatif.EXAMPLE_KM
    if not a.example:
        assert a.km_one_way == mine.profile.lifestyle.commute_km_one_way


def test_week_counts_days_and_streak() -> None:
    today = date(2026, 11, 26)
    d = [today - timedelta(days=i) for i in range(10)]
    log = {"a": [d[0], d[1], d[1], d[2]], "b": [d[2], d[8]], "c": [d[4]]}
    w = week(log, today)
    assert [n for _, n in w.days] == [0, 0, 1, 0, 2, 1, 1]  # oldest first; duplicates ignored
    assert w.counts == {"a": 3, "b": 1, "c": 1} and w.active_days == 4 and w.streak == 3
    assert week({"a": [d[1], d[2]]}, today).streak == 2  # nothing yet today: count from yesterday
    assert week({}, today).streak == 0


def test_today_and_alternatives_fragments(client: TestClient) -> None:
    set_location(client, *DELHI)
    html = client.post("/fragments/today", json={"profile": FULL_PROFILE}).text
    assert html.count('class="check-btn"') == 3 and "Mark as done:" in html
    alt = client.post("/fragments/alternatives", json={"profile": {}}).text
    assert "data-whatif" in alt and "Example: 12 km each way by Car (petrol)" in alt
    mine = client.post("/fragments/alternatives", json={"profile": FULL_PROFILE}).text
    assert "data-whatif" in mine and "done-toggle" in mine
    hacks = client.post("/fragments/hacks", json={"profile": FULL_PROFILE}).text
    assert 'role="tablist"' in hacks and 'role="tabpanel"' in hacks


def test_web_shell_has_menu_place_card_and_chat_dock(client: TestClient) -> None:
    html = client.get("/dashboard").text  # no location yet: picker, no dock
    assert "Choose your city" in html and "data-chat-dock" not in html
    set_location(client, *DELHI)
    html = client.get("/dashboard").text
    assert "data-place-card" in html and 'data-lat="28.6"' in html
    assert "data-chat-dock" in html and "Can my kids play outside today?" in html
    assert "Feeling unwell? Get help" in html


def test_plain_turns_ai_codes_into_labels() -> None:
    from clearair.ui.templating import plain

    assert plain("car_petrol", t) == "Car (petrol)"
    assert plain("lpg", t) == "LPG"
    assert plain("some_new_code", t) == "Some new code"
    assert plain("Electric heater", t) == "Electric heater"  # normal text untouched
