"""Onboarding, settings and AI fragment routes (rule-based planner by default in tests)."""

import re

import pytest
from fastapi.testclient import TestClient

from clearair import location as loc
from clearair.ai.provider import RateLimited
from clearair.ai.throttle import Throttle
from clearair.deps import get_provider, get_throttle
from clearair.main import create_app
from tests.test_air_routes import DELHI, set_location
from tests.test_impact import FULL_PROFILE


def post_fragment(client: TestClient, kind: str, **extra: object):
    return client.post(f"/fragments/{kind}", json={"profile": FULL_PROFILE, **extra})


@pytest.mark.parametrize("path", ["/onboarding", "/settings"])
def test_setup_pages_render(client: TestClient, path: str) -> None:
    res = client.get(path)
    assert res.status_code == 200 and "<h1" in res.text


def test_onboarding_has_four_steps_and_never_asks_for_names(client: TestClient) -> None:
    html = client.get("/onboarding").text
    assert html.count("data-step") >= 4
    assert "data-skip" in html
    assert 'name="name"' not in html and "Your name" not in html


@pytest.mark.parametrize("path", ["/plan", "/indoor", "/alternatives"])
def test_ai_pages_ask_for_location_first_then_load_fragment(client: TestClient, path: str) -> None:
    assert "data-ai-fragment" not in client.get(path).text  # location picker instead
    set_location(client, *DELHI)
    html = client.get(path).text
    assert "data-ai-fragment" in html and "data-need-profile" in html


def test_plan_fragment_renders_rule_based_plan_with_impact_numbers(client: TestClient) -> None:
    set_location(client, *DELHI)
    res = post_fragment(client, "plan")
    assert res.status_code == 200
    assert "Your top 3 actions" in res.text and "Hour by hour" in res.text
    assert "built-in guidance" in res.text  # rules banner, no AI configured
    assert "How we estimated this" in res.text  # impact chip with assumptions


@pytest.mark.parametrize("kind", ["hacks", "alternatives"])
def test_other_fragments_render(client: TestClient, kind: str) -> None:
    set_location(client, *DELHI)
    assert post_fragment(client, kind).status_code == 200


def test_tomorrow_plan_renders(client: TestClient) -> None:
    set_location(client, *DELHI)
    assert post_fragment(client, "plan", day="tomorrow").status_code == 200


def test_fragment_without_location_is_a_friendly_400(client: TestClient) -> None:
    res = post_fragment(client, "plan")
    assert res.status_code == 400 and "Choose your location" in res.text


def test_fragment_rejects_bad_profile_and_unknown_kind(client: TestClient) -> None:
    set_location(client, *DELHI)
    bad = client.post("/fragments/plan", json={"profile": {"household": {"adults": -3}}})
    assert bad.status_code == 422
    assert client.post("/fragments/nope", json={"profile": {}}).status_code == 422


def test_fragment_rejects_cross_site_posts(client: TestClient) -> None:
    set_location(client, *DELHI)
    res = client.post(
        "/fragments/plan",
        json={"profile": FULL_PROFILE},
        headers={"origin": "https://evil.example"},
    )
    assert res.status_code == 403


def test_fragment_is_throttled_per_client(client: TestClient) -> None:
    set_location(client, *DELHI)
    throttle = Throttle(limit=1)
    client.app.dependency_overrides[get_throttle] = lambda: throttle  # type: ignore[attr-defined]
    assert post_fragment(client, "hacks").status_code == 200
    limited = post_fragment(client, "hacks")
    assert limited.status_code == 429 and "wait a few minutes" in limited.text


def test_rate_limited_ai_shows_the_busy_banner_with_rule_based_output(client: TestClient) -> None:
    class Limited:
        name = "limited"

        async def complete_json(self, **_: object) -> str:
            raise RateLimited(None)

    set_location(client, *DELHI)
    client.app.dependency_overrides[get_provider] = lambda: Limited()  # type: ignore[attr-defined]
    res = post_fragment(client, "alternatives")
    assert res.status_code == 200 and "AI suggestions are busy" in res.text


def test_upstream_failure_gives_a_friendly_503(client: TestClient, openmeteo) -> None:  # type: ignore[no-untyped-def]
    set_location(client, *DELHI)
    openmeteo.fail_air = True
    res = post_fragment(client, "plan")
    assert res.status_code == 503 and "couldn't load air-quality" in res.text.replace("&#39;", "'")


def test_clear_forgets_location(client: TestClient) -> None:
    set_location(client, *DELHI)
    res = client.post("/settings/clear")
    assert res.status_code == 204
    assert loc.COOKIE_NAME not in client.cookies or not client.cookies.get(loc.COOKIE_NAME)
    assert (
        client.post("/settings/clear", headers={"origin": "https://evil.example"}).status_code
        == 403
    )


def test_no_secrets_in_static_bundle() -> None:
    from clearair.ui.templating import STATIC_DIR

    text = "".join(p.read_text(encoding="utf-8", errors="ignore") for p in STATIC_DIR.rglob("*.js"))
    assert "GROQ" not in text.upper() and "gsk_" not in text


def test_create_app_builds_provider_state() -> None:
    app = create_app()
    with TestClient(app):
        assert app.state.provider is None  # MOCK_AI default: rule-based planner


def test_worse_options_are_not_shown_as_negative_savings(client: TestClient) -> None:
    """Switching to the bus can raise exposure: say "More", never "Less ... -6%"."""
    set_location(client, *DELHI)
    html = post_fragment(client, "plan").text
    assert "Less PM2.5 breathed in:</span> <strong>-" not in html
    assert "Lower-emission option:</strong> Lower-emission option" not in html
    assert re.search(r"(More|Change in) PM2\.5 breathed in", html)
