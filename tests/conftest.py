from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from clearair.config import get_settings
from clearair.deps import get_now
from clearair.main import create_app
from tests.fakes import NOW, FakeOpenMeteo


@pytest.fixture(autouse=True)
def _isolated_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Tests never read a developer's .env and always start in mock-AI mode."""
    monkeypatch.chdir(Path(__file__).parent)  # no .env here
    monkeypatch.setenv("MOCK_AI", "true")
    for var in (
        "GROQ_API_KEY",
        "GEMINI_API_KEY",
        "AI_PROVIDER",
        "FEATURE_COMMUNITY",
        "DEBUG",
        "UPSTASH_REDIS_REST_URL",
        "UPSTASH_REDIS_REST_TOKEN",
    ):
        monkeypatch.delenv(var, raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def openmeteo() -> FakeOpenMeteo:
    return FakeOpenMeteo()


@pytest.fixture
def app(openmeteo: FakeOpenMeteo) -> FastAPI:
    application = create_app(transport=openmeteo.transport)
    application.dependency_overrides[get_now] = lambda: NOW
    return application


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client
