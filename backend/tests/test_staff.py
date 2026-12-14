import asyncio
from uuid import UUID

import httpx2 as http
import psycopg
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo
from pydantic import HttpUrl, SecretStr
from test_database_baseline import new_id, run_migration

from balagh.core.config import Settings
from balagh.main import app
from balagh.processing.database import Database
from balagh.staff.auth import COOKIE, PASSWORDS
from balagh.staff.bootstrap import Admin, create_admin
from balagh.staff.reports import sign_attachment

ORIGIN = "https://staff.example"
PASSWORD = "synthetic password for tests"
LOGIN = "/api/v1/auth/staff/login"
QUEUE = "/api/v1/staff/reports"


def setup_staff(postgres: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> Database:
    run_migration(postgres, "upgrade", "head")
    dsn = make_conninfo(**postgres)
    monkeypatch.setenv("STAFF_REVIEW_ENABLED", "true")
    monkeypatch.setenv("PROCESSING_DATABASE_URL", dsn)
    monkeypatch.setenv("SESSION_SECRET", "fixture-" * 5)
    monkeypatch.setenv("ALLOWED_ORIGINS", ORIGIN)
    return Database(dsn)


def login(client: TestClient, username: str) -> str:
    response = client.post(
        LOGIN,
        headers={"Origin": ORIGIN},
        json={"username": username, "password": PASSWORD},
    )
    assert response.status_code == 200, response.text
    assert "HttpOnly" in response.headers["set-cookie"]
    assert "Secure" in response.headers["set-cookie"]
    assert response.headers["cache-control"] == "no-store"
    return str(response.json()["csrf_token"])


def add_tenant(connection: psycopg.Connection, code: str) -> UUID:
    return new_id(
        connection,
        "INSERT INTO municipalities(name,code) VALUES (%s,%s) RETURNING id",
        (code, code),
    )


def test_staff_scope_and_session_guards(
    postgres: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    database = setup_staff(postgres, monkeypatch)
    with psycopg.connect(make_conninfo(**postgres)) as connection:
        town, other = add_tenant(connection, "town"), add_tenant(connection, "other")
        department = new_id(
            connection,
            "INSERT INTO departments(municipality_id,name) VALUES (%s,'Works') RETURNING id",
            (town,),
        )
        employee = new_id(
            connection,
            """
            INSERT INTO staff_accounts
                (municipality_id,username,password_hash,full_name,role,department_id)
            VALUES (%s,'worker',%s,'Fixture Employee','EMPLOYEE',%s) RETURNING id
            """,
            (town, PASSWORDS.hash(PASSWORD), department),
        )
        connection.execute(
            """
            INSERT INTO staff_accounts
                (municipality_id,username,password_hash,full_name,role,department_id)
            VALUES (%s,'head',%s,'Fixture Head','HEAD',%s)
            """,
            (town, PASSWORDS.hash(PASSWORD), department),
        )
        report_ids = []
        for tenant, reference, telegram_id in [(town, "A", 42), (town, "B", 43), (other, "C", 44)]:
            citizen = new_id(
                connection,
                """
                INSERT INTO citizen_accounts(municipality_id,telegram_user_id) VALUES (%s,%s)
                RETURNING id
                """,
                (tenant, telegram_id),
            )
            category = new_id(
                connection,
                """
                INSERT INTO issue_categories(municipality_id,name,slug,
                    review_target_hours,resolution_target_hours)
                VALUES (%s,'Roads',%s,24,48) RETURNING id
                """,
                (tenant, reference),
            )
            report_ids.append(
                new_id(
                    connection,
                    """
                INSERT INTO reports(municipality_id,citizen_id,category_id,reference,
                    description,input_method,status,client_nonce,current_department_id,
                    current_employee_id)
                VALUES (%s,%s,%s,%s,'Test issue','TEXT','SUBMITTED',gen_random_uuid(),%s,%s)
                RETURNING id
                """,
                    (
                        tenant,
                        citizen,
                        category,
                        reference,
                        department if reference == "A" else None,
                        employee if reference == "A" else None,
                    ),
                )
            )
        for index in (0, 2):
            connection.execute(
                "UPDATE reports SET latitude=%s,longitude=35 WHERE id=%s",
                (32 + index, report_ids[index]),
            )
    admin = Admin(municipality_id=town, username="admin", name="Fixture Admin")
    asyncio.run(create_admin(database, admin, PASSWORD))
    with pytest.raises(ValueError, match="already"):
        asyncio.run(create_admin(database, admin, PASSWORD))
    with TestClient(app, base_url=ORIGIN) as client:
        assert client.get(QUEUE).status_code == 401
        invalid = client.post(
            LOGIN,
            headers={"Origin": ORIGIN},
            json={
                "username": "admin",
                "password": "private" * 100,
            },
        )
        assert invalid.status_code == 422 and "private" not in invalid.text
        csrf = login(client, "admin")
        assert {row["reference"]: row["latitude"] for row in client.get(QUEUE).json()} == {
            "A": 32,
            "B": None,
        }
        assert client.get(QUEUE + "?q=none").json() == []
        assert client.get(f"{QUEUE}/{report_ids[2]}").status_code == 404
        assert client.post("/api/v1/auth/logout", headers={"Origin": ORIGIN}).status_code == 403
        logout = client.post(
            "/api/v1/auth/logout", headers={"Origin": ORIGIN, "X-CSRF-Token": csrf}
        )
        assert logout.status_code == 204 and client.get(QUEUE).status_code == 401
        for username in ("head", "worker"):
            login(client, username)
            assert [
                (r["reference"], r["latitude"], r["longitude"]) for r in client.get(QUEUE).json()
            ] == [("A", 32, 35)]
            assert client.get(f"{QUEUE}/{report_ids[1]}").status_code == 404
            assert (
                client.get(f"/api/v1/reports/{report_ids[1]}/media/{report_ids[0]}/url").status_code
                == 404
            )
        with psycopg.connect(make_conninfo(**postgres)) as connection:
            connection.execute("UPDATE staff_sessions SET expires_at=now()")
            assert connection.execute(
                "SELECT count(*) FROM audit_logs WHERE action='STAFF_BOOTSTRAP'"
            ).fetchone() == (1,)
        assert client.get(QUEUE).status_code == 401
        login(client, "worker")
        with psycopg.connect(make_conninfo(**postgres)) as connection:
            connection.execute("UPDATE staff_accounts SET is_active=false WHERE id=%s", (employee,))
        assert client.get(QUEUE).status_code == 401
        assert client.cookies.get(COOKIE)


def test_private_media_signing_rejects_unexpected_urls() -> None:
    settings = Settings(
        _env_file=None,
        supabase_url=HttpUrl("https://storage.example"),
        private_media_bucket="private",
        supabase_service_role_key=SecretStr("fixture-only"),
    )
    path = "/object/sign/private/fixture/object"
    responses = iter([path + "?token=test.signed.value", "https://elsewhere.example" + path])

    def respond(request: http.Request) -> http.Response:
        assert request.url.path == "/storage/v1" + path
        assert request.headers["authorization"] == "Bearer fixture-only"
        return http.Response(200, json={"signedURL": next(responses)})

    async def check() -> None:
        async with http.AsyncClient(transport=http.MockTransport(respond)) as client:
            assert await sign_attachment(settings, client, "fixture/object") == (
                "https://storage.example/storage/v1" + path + "?token=test.signed.value"
            )
            with pytest.raises(HTTPException) as error:
                await sign_attachment(settings, client, "fixture/object")
            assert error.value.status_code == 503

    asyncio.run(check())
