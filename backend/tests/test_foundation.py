import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from balagh.core.config import Settings
from balagh.main import app


def test_health(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RENDER_GIT_COMMIT", "a" * 40)
    with TestClient(app) as client:
        response = client.get("/api/v1/health")
    assert response.headers["X-Balagh-Release"] == "a" * 40
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_invalid_ttl_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WEBSITE_AUTH_TOKEN_TTL_SECONDS", "0")
    with pytest.raises(ValidationError):
        Settings()
