"""One browser happy path: city -> my family -> Today (+ chat dock) -> my day -> chat -> impact.

Runs the real app on a local port with the recorded Open-Meteo fixtures (no network).
Skipped when Chromium is missing (`uv run playwright install chromium`).
"""

import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
import uvicorn
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from clearair.config import get_settings
from clearair.deps import get_now
from clearair.main import create_app
from tests.fakes import NOW, FakeOpenMeteo


@pytest.fixture(scope="module")
def base_url() -> Iterator[str]:
    # Module-scoped, so it runs before conftest's per-test isolation: isolate here too, or the
    # server would read a developer's .env and call a real AI provider.
    with pytest.MonkeyPatch.context() as mp:
        mp.chdir(Path(__file__).parent)
        mp.setenv("MOCK_AI", "true")
        get_settings.cache_clear()
        yield from _serve()
    get_settings.cache_clear()


def _serve() -> Iterator[str]:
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

            # My family: one page of optional answers, saved on the device.
            page.click('[data-step="children"][data-delta="1"]')
            page.click('[data-choices="heating"] [data-value="wood"]')
            page.click("button[form=family]")
            page.wait_for_url("**/dashboard")
            assert page.evaluate("localStorage.getItem('clearair-profile')") is not None

            # Today: live answers, and the plan's three things to tick off.
            page.wait_for_selector(".check-btn", timeout=15000)
            page.click(".check-btn")
            page.wait_for_selector("text=1 of 3 done")
            # The floating Ask ClearAir dock answers from the live data.
            page.click("[data-dock-open]")
            page.click("[data-dock-panel] [data-starter]")
            page.wait_for_selector("[data-dock-panel] >> text=Right now the air is", timeout=15000)
            page.keyboard.press("Escape")

            page.goto(f"{base_url}/plan")
            page.wait_for_selector("text=Your top 3 actions", timeout=15000)

            # Ask ClearAir: a starter question gets an answer.
            page.goto(f"{base_url}/chat")  # same conversation as the dock (this tab)
            page.wait_for_selector("text=Right now the air is", timeout=15000)
            page.fill("#q", "And for a run later?")
            page.press("#q", "Enter")
            page.wait_for_function(
                "document.querySelectorAll('[data-chat-log] [data-text]').length >= 2"
                " && !document.querySelector('[data-chat-log]').ariaBusy?.startsWith('t')"
            )

            # My impact: tick an action and see the total appear.
            page.goto(f"{base_url}/impact")
            page.click("[data-log]")
            page.wait_for_selector(r"text=/\d+ actions? logged/", timeout=15000)
            page.wait_for_selector("text=Things done each day")
        finally:
            browser.close()
