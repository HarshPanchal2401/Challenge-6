"""One browser happy path: pick a city -> onboard (skip) -> see the daily plan.

Runs the real app on a local port with the recorded Open-Meteo fixtures (no network).
Skipped when Chromium is missing (`uv run playwright install chromium`).
"""

import socket
import threading
import time
from collections.abc import Iterator

import pytest
import uvicorn
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from clearair.deps import get_now
from clearair.main import create_app
from tests.fakes import NOW, FakeOpenMeteo


@pytest.fixture(scope="module")
def base_url() -> Iterator[str]:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    app = create_app(transport=FakeOpenMeteo().transport)
    app.dependency_overrides[get_now] = lambda: NOW
    server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)


def test_happy_path_location_onboarding_plan(base_url: str) -> None:
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except PlaywrightError:
            pytest.skip("Chromium not installed")
        page = browser.new_page()
        try:
            page.goto(f"{base_url}/location?next=/onboarding")
            page.fill("#location-q", "Delhi")
            page.click("button[type=submit]")
            page.click("#location-results button, [data-location-picker] ul button")
            page.wait_for_url("**/onboarding")

            page.click("[data-next]")  # step 2: household
            page.fill("[data-path='household.children']", "1")
            page.click("[data-skip]")  # saves what's filled in, defaults for the rest
            page.wait_for_url("**/plan")

            page.wait_for_selector("text=Your top 3 actions", timeout=15000)
            assert page.locator("#timeline").count() == 1
            assert page.evaluate("localStorage.getItem('clearair-profile')") is not None
        finally:
            browser.close()
