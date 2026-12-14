import asyncio
from unittest.mock import AsyncMock

import psycopg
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


def test_readiness_slow_database_and_failure_modes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PROCESSING_DATABASE_URL", "fixture")
    monkeypatch.setenv("REPORT_WORKFLOW_ENABLED", "true")
    connection = AsyncMock()
    connection.__aenter__.return_value = connection
    connect = AsyncMock(return_value=connection)
    monkeypatch.setattr("balagh.main.AsyncConnection.connect", connect)

    async def slow_read() -> list[tuple[str]]:
        await asyncio.sleep(2.05)
        return [("0020",)]

    fetch = connection.execute.return_value.fetchall
    fetch.side_effect = slow_read
    with TestClient(app) as client:
        assert client.get("/api/v1/ready").status_code == 200
        fetch.side_effect = None
        for rows in ([], [("0019",)], [("0020",), ("0019",)]):
            fetch.return_value = rows
            assert client.get("/api/v1/ready").status_code == 503
        for failure in (TimeoutError(), psycopg.OperationalError("fixture")):
            connect.side_effect = failure
            response = client.get("/api/v1/ready")
            assert response.status_code == 503 and "fixture" not in response.text
        assert client.get("/api/v1/health").status_code == 200
