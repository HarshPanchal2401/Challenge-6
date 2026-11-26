"""Phase 2 web layer: API routes, location flow, dashboard and landing, caching and failures."""

import re
from datetime import timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient

from clearair import location as loc
from clearair.deps import get_now
from tests.fakes import DELHI, KRAKOW, NOW, FakeOpenMeteo

AQ_HOST = "air-quality-api.open-meteo.com"
WX_HOST = "api.open-meteo.com"
GEO_HOST = "geocoding-api.open-meteo.com"


def set_location(client: TestClient, lat: float, lon: float, name: str = "Delhi") -> None:
    res = client.post(
        "/location",
        data={"lat": lat, "lon": lon, "name": name, "region": "Delhi", "country": "India"},
        follow_redirects=False,
    )
    assert res.status_code == 303


# ----------------------------------------------------------------------- API --


def test_air_quality_api_returns_summary(client: TestClient, openmeteo: FakeOpenMeteo) -> None:
    res = client.get("/api/air-quality", params={"lat": 28.6139, "lon": 77.209})
    assert res.status_code == 200
    body = res.json()
    assert body["timezone"] == "Asia/Kolkata"
    assert body["current"]["us"]["scale"] == "us"
    assert body["current"]["dominant"] == "pm2_5"
    assert len(body["chart"]) == 48
    assert body["stale"] is False
    # Coordinates were rounded to 0.1° before leaving the server.
    sent = next(r for r in openmeteo.calls if r.url.host == AQ_HOST)
    assert (sent.url.params["latitude"], sent.url.params["longitude"]) == ("28.6", "77.2")
    assert sent.url.params["timeformat"] == "unixtime"


def test_air_quality_is_cached_per_rounded_point(
    client: TestClient, openmeteo: FakeOpenMeteo
) -> None:
    client.get("/api/air-quality", params={"lat": 28.61, "lon": 77.21})
    client.get("/api/air-quality", params={"lat": 28.64, "lon": 77.18})  # same 0.1° cell
    assert openmeteo.count(AQ_HOST) == 1
    client.get("/api/air-quality", params={"lat": KRAKOW[0], "lon": KRAKOW[1]})
    assert openmeteo.count(AQ_HOST) == 2


def test_air_quality_validates_coordinates(client: TestClient) -> None:
    assert client.get("/api/air-quality", params={"lat": 95, "lon": 0}).status_code == 422
    assert client.get("/api/air-quality", params={"lat": "x", "lon": 0}).status_code == 422


def test_air_quality_upstream_failure_is_503(client: TestClient, openmeteo: FakeOpenMeteo) -> None:
    openmeteo.fail_air = True
    res = client.get("/api/air-quality", params={"lat": DELHI[0], "lon": DELHI[1]})
    assert res.status_code == 503


def test_weather_failure_still_returns_air_quality(
    client: TestClient, openmeteo: FakeOpenMeteo
) -> None:
    openmeteo.fail_weather = True
    body = client.get("/api/air-quality", params={"lat": DELHI[0], "lon": DELHI[1]}).json()
    assert body["current"]["wind_speed_ms"] is None
    assert body["current"]["us"]["value"] > 0


def test_geocode_api(client: TestClient, openmeteo: FakeOpenMeteo) -> None:
    places = client.get("/api/geocode", params={"q": "Delhi"}).json()
    assert places[0]["name"] == "Delhi"
    assert {"latitude", "longitude", "country"} <= places[0].keys()
    assert client.get("/api/geocode", params={"q": "zzqx"}).json() == []
    client.get("/api/geocode", params={"q": "  DELHI "})  # normalised -> cache hit
    assert openmeteo.count(GEO_HOST) == 2
    assert client.get("/api/geocode", params={"q": "d"}).status_code == 422


def test_geocode_upstream_failure_is_503(client: TestClient, openmeteo: FakeOpenMeteo) -> None:
    openmeteo.fail_geocode = True
    assert client.get("/api/geocode", params={"q": "Delhi"}).status_code == 503


# ------------------------------------------------------------------ location --


def test_location_cookie_round_trip_and_rounding() -> None:
    saved = loc.SavedLocation(lat=28.6139, lon=77.2090, name="  New   Delhi ", country="India")
    assert (saved.lat, saved.lon, saved.name) == (28.6, 77.2, "New Delhi")
    assert loc.decode(loc.encode(saved)) == saved
    assert loc.decode("not-base64!!") is None
    assert loc.decode(loc.encode(saved)[:-4]) is None
    assert saved.label == "New Delhi, India"


def test_safe_next_blocks_open_redirects() -> None:
    assert loc.safe_next("/plan") == "/plan"
    for bad in ("//evil.com", "https://evil.com", "/x?y=1", "javascript:alert(1)", None, ""):
        assert loc.safe_next(bad) == "/dashboard"


def test_post_location_sets_cookie_and_redirects(client: TestClient) -> None:
    res = client.post(
        "/location",
        data={"lat": "28.6139", "lon": "77.2090", "name": "Delhi", "next": "/plan"},
        follow_redirects=False,
    )
    assert res.status_code == 303
    assert res.headers["location"] == "/plan"
    cookie = res.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie
    saved = loc.decode(client.cookies[loc.COOKIE_NAME])
    assert saved is not None and (saved.lat, saved.lon) == (28.6, 77.2)


def test_post_location_from_device_gets_default_name(client: TestClient) -> None:
    client.post("/location", data={"lat": 50.06, "lon": 19.94, "source": "device"})
    saved = loc.decode(client.cookies[loc.COOKIE_NAME])
    assert saved is not None and (saved.name, saved.source) == ("My location", "device")


def test_post_location_rejects_cross_site_and_bad_input(client: TestClient) -> None:
    res = client.post(
        "/location", data={"lat": 1, "lon": 1}, headers={"origin": "https://evil.example"}
    )
    assert res.status_code == 403
    assert client.post("/location", data={"lat": 91, "lon": 1}).status_code == 422
    assert client.post("/location", data={"lat": "abc", "lon": 1}).status_code == 422


def test_location_search_page_works_without_js(client: TestClient) -> None:
    html = client.get("/location", params={"q": "Delhi"}).text
    assert "places found" in html
    assert 'action="/location" method="post"' in html
    assert 'name="lat" value="28.65195"' in html


def test_location_results_fragment(client: TestClient) -> None:
    html = client.get("/location/results", params={"q": "zzqx"}).text
    assert "No places found" in html
    assert "<html" not in html
    assert client.get("/location/results", params={"q": "d"}).text.strip() == ""


# ----------------------------------------------------------------- dashboard --


def test_dashboard_without_location_shows_picker(
    client: TestClient, openmeteo: FakeOpenMeteo
) -> None:
    html = client.get("/dashboard").text
    assert "Choose your location" in html
    assert openmeteo.count(AQ_HOST) == 0


def test_dashboard_renders_hero_chart_and_windows(client: TestClient) -> None:
    set_location(client, *DELHI)
    html = client.get("/dashboard").text
    assert "Delhi, India" in html
    assert 'data-testid="headline"' in html
    assert re.search(
        r'<html lang="en" dir="ltr" data-air="(unhealthy|very-unhealthy|hazardous|usg)"', html
    )
    assert "Main pollutant: PM2.5 (fine particles)" in html
    assert "PM2.5 over the next 48 hours" in html
    assert "data-chart-plot" in html and "/static/js/chart.js" in html
    assert html.count('<tr class="border-t') == 48  # table view: one row per hour
    assert "Cleanest air today" in html and html.count("bar-") >= 18  # next 18 hours
    assert "Go outside?" in html and "Open windows?" in html and "Wear a mask?" in html
    assert "European AQI" in html and "India NAQI" in html
    assert "Forecast updated" in html


def test_dashboard_shows_friendly_error_when_upstream_down(
    client: TestClient, openmeteo: FakeOpenMeteo
) -> None:
    set_location(client, *DELHI)
    openmeteo.fail_air = True
    res = client.get("/dashboard")
    assert res.status_code == 200
    assert (
        "couldn&#39;t load air-quality data" in res.text
        or "couldn't load air-quality data" in res.text
    )
    assert "Try again" in res.text


def test_dashboard_serves_stale_data_with_notice(
    client: TestClient, openmeteo: FakeOpenMeteo, app: FastAPI
) -> None:
    set_location(client, *DELHI)
    client.get("/dashboard")  # warm the cache
    openmeteo.fail_air = True
    app.dependency_overrides[get_now] = lambda: NOW + timedelta(hours=1)  # cache no longer fresh
    html = client.get("/dashboard").text
    assert "Live data is temporarily unavailable" in html
    assert 'data-testid="headline"' in html


# ------------------------------------------------------------------- landing --


def test_landing_without_location_shows_search(
    client: TestClient, openmeteo: FakeOpenMeteo
) -> None:
    html = client.get("/").text
    assert 'id="location-q"' in html
    assert "/static/js/location.js" in html
    assert openmeteo.count(AQ_HOST) == 0


def test_landing_with_saved_location_shows_live_aqi(client: TestClient) -> None:
    set_location(client, *KRAKOW, name="Kraków")
    html = client.get("/").text
    assert "Kraków" in html
    assert "See the full forecast" in html
    assert 'data-testid="headline"' not in html  # the full hero lives on the dashboard
    assert "location.js" not in html  # no picker JS needed


def test_landing_suggests_city_from_platform_headers(client: TestClient) -> None:
    headers = {
        "x-vercel-ip-latitude": "28.61",
        "x-vercel-ip-longitude": "77.20",
        "x-vercel-ip-city": "New%20Delhi",
        "x-vercel-ip-country": "IN",
    }
    html = client.get("/", headers=headers).text
    assert "you seem to be near New Delhi, IN" in html
    assert "Use this location" in html
    assert loc.COOKIE_NAME not in client.cookies  # nothing saved until the user confirms
