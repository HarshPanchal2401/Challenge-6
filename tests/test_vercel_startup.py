from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from clearair.cache import MemoryCache
from clearair.main import create_app


def test_vercel_starts_without_a_writable_project_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.chdir(tmp_path)
    # A file at this path makes it impossible for SQLite to create the cache directory.
    (tmp_path / ".cache").touch()
    app = create_app()
    with TestClient(app) as client:
        assert isinstance(app.state.cache, MemoryCache)
        assert client.get("/api/health").json()["status"] == "ok"
        assert client.get("/").status_code == 200
