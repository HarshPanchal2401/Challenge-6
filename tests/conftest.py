from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from clearair.config import get_settings
from clearair.main import create_app


@pytest.fixture(autouse=True)
def _isolated_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Tests never read a developer's .env and always start in mock-AI mode."""
    monkeypatch.chdir(Path(__file__).parent)  # no .env here
    monkeypatch.setenv("MOCK_AI", "true")
    for var in ("GROQ_API_KEY", "FEATURE_COMMUNITY", "DEBUG"):
        monkeypatch.delenv(var, raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())
