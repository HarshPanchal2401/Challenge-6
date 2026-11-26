"""Phase 1: app shell smoke tests (routing, layout, safety content, headers, i18n)."""

import pytest
from fastapi.testclient import TestClient

from clearair.config import get_settings
from clearair.i18n import load_messages, translate
from clearair.ui.icons import ICON_NAMES, icon
from clearair.ui.navigation import PAGES

SHELL_PATHS = ["/", *(p.path for p in PAGES if p.feature_flag is None)]


@pytest.mark.parametrize("path", SHELL_PATHS)
def test_every_page_renders_with_disclaimer_and_emergency(client: TestClient, path: str) -> None:
    res = client.get(path)
    assert res.status_code == 200
    html = res.text
    assert 'id="emergency" popover' in html  # emergency guidance on every page
    assert "not medical advice" in html  # persistent health disclaimer
    assert 'href="#main"' in html  # skip link
    assert '<html lang="en" dir="ltr"' in html


def test_nav_marks_current_page(client: TestClient) -> None:
    html = client.get("/plan").text
    assert 'href="/plan" class="nav-link" aria-current="page"' in html


def test_community_is_behind_feature_flag(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert client.get("/community").status_code == 404
    assert 'href="/community"' not in client.get("/").text

    monkeypatch.setenv("FEATURE_COMMUNITY", "true")
    get_settings.cache_clear()
    assert client.get("/community").status_code == 200
    assert 'href="/community"' in client.get("/").text


def test_unknown_page_renders_friendly_404(client: TestClient) -> None:
    res = client.get("/does-not-exist")
    assert res.status_code == 404
    assert "Page not found" in res.text


def test_unknown_api_route_returns_json_404(client: TestClient) -> None:
    res = client.get("/api/does-not-exist")
    assert res.status_code == 404
    assert res.json() == {"detail": "Not Found"}


def test_health_reports_mock_mode_without_key(client: TestClient) -> None:
    assert client.get("/api/health").json() == {
        "status": "ok",
        "version": "0.1.0",
        "ai_mode": "mock",
    }


def test_security_headers(client: TestClient) -> None:
    headers = client.get("/").headers
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["x-frame-options"] == "DENY"
    assert "geolocation=(self)" in headers["permissions-policy"]


def test_versioned_static_assets_are_cached_long_term(client: TestClient) -> None:
    html = client.get("/").text
    assert "/static/css/app.css?v=" in html
    versioned = client.get("/static/css/app.css?v=1")
    assert versioned.status_code == 200
    assert "immutable" in versioned.headers["cache-control"]
    assert "immutable" not in client.get("/static/css/app.css").headers.get("cache-control", "")


def test_api_docs_hidden_unless_debug(client: TestClient) -> None:
    assert client.get("/api/docs").status_code == 404


# ------------------------------------------------------------------- i18n --


def test_translate_falls_back_to_english_then_key() -> None:
    assert translate("pl", "app.name") == "ClearAir"  # missing catalog -> English
    assert translate("en", "no.such.key") == "no.such.key"
    assert translate("en", "theme.toggle", mode="Dark") == "Change colour theme (currently: Dark)"
    assert translate("en", "theme.toggle", wrong="x").startswith("Change colour theme")


def test_locale_without_catalog_is_not_selected(client: TestClient) -> None:
    """An Urdu browser must not get English text laid out right-to-left."""
    html = client.get("/", headers={"accept-language": "ur-PK,ur;q=0.9"}).text
    assert '<html lang="en" dir="ltr"' in html


def test_every_nav_key_has_english_copy() -> None:
    messages = load_messages("en")
    for page in PAGES:
        assert f"nav.{page.key}" in messages or not page.in_nav
        assert f"pages.{page.key}.title" in messages


# ------------------------------------------------------------------ icons --


def test_icons_are_decorative_by_default_and_labelled_on_request() -> None:
    assert 'aria-hidden="true"' in icon("wind")
    labelled = icon("wind", label='Air "quality"')
    assert 'role="img"' in labelled
    assert "&#34;quality&#34;" in labelled  # label is escaped


def test_icons_used_by_nav_exist() -> None:
    assert {p.icon for p in PAGES} <= ICON_NAMES
    with pytest.raises(KeyError):
        icon("nope")
