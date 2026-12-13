"""Exercise the release API and indexer through non-owner database roles."""

import asyncio
from collections.abc import Iterator
from uuid import UUID

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo
from test_database_baseline import run_migration
from test_durable_processing import seed

from balagh.knowledge.editions import index_one
from balagh.knowledge.search import retrieve, sources_active
from balagh.main import app
from balagh.processing.database import Database
from balagh.staff.auth import PASSWORDS

Release = tuple[TestClient, Database, UUID, str]
VECTOR = "[" + ",".join(["1"] + ["0"] * 383) + "]"


class Model:
    def passage_tokens(self, text: str) -> int:
        return len(text.split()) + 2

    def encode_many(self, texts: list[str], *, query: bool = False) -> list[str]:
        return [VECTOR] * len(texts)


def sign_in(client: TestClient, name: str) -> None:
    response = client.post(
        "/api/v1/auth/staff/login", json={"username": name, "password": "fixture password"}
    )
    assert response.status_code == 200
    client.headers["X-CSRF-Token"] = response.json()["csrf_token"]


@pytest.fixture()
def release(postgres: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> Iterator[Release]:
    run_migration(postgres, "upgrade", "head")
    tenant = seed(postgres)
    owner = make_conninfo(**postgres)
    with psycopg.connect(owner) as conn:
        conn.execute("CREATE ROLE api_login LOGIN IN ROLE balagh_api")
        conn.execute("CREATE ROLE worker_login LOGIN IN ROLE balagh_worker")
        conn.execute(
            """INSERT INTO staff_accounts
        (municipality_id,username,password_hash,full_name,role)
        VALUES (%s,'admin',%s,'Fixture','ADMIN')""",
            (tenant, PASSWORDS.hash("fixture password")),
        )
    for name, value in {
        "PROCESSING_DATABASE_URL": make_conninfo(owner, user="api_login"),
        "STAFF_REVIEW_ENABLED": "true",
        "CITIZEN_LIFECYCLE_ENABLED": "true",
        "REPORT_WORKFLOW_ENABLED": "true",
        "ALLOWED_ORIGINS": "https://testserver",
        "SESSION_SECRET": "x" * 32,
    }.items():
        monkeypatch.setenv(name, value)
    with TestClient(app, base_url="https://testserver") as client:
        client.headers["Origin"] = "https://testserver"
        sign_in(client, "admin")
        yield client, Database(make_conninfo(owner, user="worker_login")), tenant, owner


def test_editions(release: Release) -> None:
    client, db, tenant, owner = release
    path = "/api/v1/staff/library"
    dept = client.post("/api/v1/staff/admin/departments", json={"name": "Water"}).json()["id"]

    def lookup() -> list[object]:
        return list(asyncio.run(retrieve(db, tenant, "fixture", VECTOR, "المياه")))

    def publish(scope: str, prev: str | None = None, content: str = "المياه") -> str:
        result = client.post(
            path,
            json={
                "title": "Guide",
                "markdown": "# Guide\n" + content,
                "visibility": scope,
                "department_id": dept if scope == "INTERNAL" else None,
                "previous": prev,
            },
        )
        assert result.status_code == 201, result.text
        doc = str(result.json()["id"])
        assert client.post(f"{path}/{doc}/approve").status_code == 204
        assert client.post(f"{path}/{doc}/approve").status_code == 409
        assert asyncio.run(index_one(db, Model(), "fixture"))
        return doc

    publish("INTERNAL")
    assert not lookup()
    result = client.post(path + "/search", json={"question": "المياه"})
    assert result.status_code == 200 and len(result.json()) == 1, result.text
    doc = publish("PUBLIC")
    assert len(lookup()) == 1
    assert asyncio.run(sources_active(db, tenant, [UUID(doc)]))
    changed = publish("PUBLIC", doc)
    assert not asyncio.run(sources_active(db, tenant, [UUID(doc)]))
    assert len(lookup()) == 1
    assert client.post(f"{path}/{changed}/retire").status_code == 204
    assert not lookup()
    bad = publish("PUBLIC", content=" ")
    with psycopg.connect(owner) as conn:
        assert conn.execute(
            "SELECT state FROM knowledge_editions WHERE id=%s", (bad,)
        ).fetchone() == ("QUEUED",)
