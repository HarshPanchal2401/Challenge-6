"""Test doubles: a fake Open-Meteo served from recorded fixtures (no network in tests)."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

FIXTURES = Path(__file__).parent / "fixtures" / "openmeteo"

# Fixtures were recorded on 2026-11-26 around 14:57 IST. "Now" for tests: 15:20 IST.
NOW = datetime(2026, 11, 26, 9, 50, tzinfo=UTC)
DELHI = (28.6, 77.2)
KRAKOW = (50.1, 19.9)


def load(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class FakeOpenMeteo:
    """httpx transport handler. Picks the fixture city from the requested latitude."""

    def __init__(self) -> None:
        self.calls: list[httpx.Request] = []
        self.fail_air = False
        self.fail_weather = False
        self.fail_geocode = False

    def _city(self, request: httpx.Request) -> str:
        return "krakow" if float(request.url.params["latitude"]) > 40 else "delhi"

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        host = request.url.host
        if host == "air-quality-api.open-meteo.com":
            if self.fail_air:
                return httpx.Response(502)
            return httpx.Response(200, json=load(f"aq_{self._city(request)}.json"))
        if host == "api.open-meteo.com":
            if self.fail_weather:
                return httpx.Response(500)
            return httpx.Response(200, json=load(f"wx_{self._city(request)}.json"))
        if host == "geocoding-api.open-meteo.com":
            if self.fail_geocode:
                return httpx.Response(503)
            name = request.url.params["name"]
            return httpx.Response(
                200, json=load("geo_delhi.json" if name.startswith("del") else "geo_empty.json")
            )
        return httpx.Response(404)

    def count(self, host: str) -> int:
        return sum(1 for r in self.calls if r.url.host == host)

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)
