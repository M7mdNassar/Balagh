import asyncio
from pathlib import Path
from uuid import UUID

import httpx2 as http
import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo
from test_database_baseline import run_migration
from test_durable_processing import LocalAdapters, action, open_draft, post

from balagh.analysis.service import Analysis
from balagh.main import app
from balagh.pilot import CATEGORIES, Category, Pilot, bootstrap, set_analysis
from balagh.pilot_preflight import inspect, target_dsn
from balagh.processing.adapters import FixtureASR, FixtureVision
from balagh.processing.database import Database
from balagh.processing.intake import Intake
from balagh.processing.jobs import Consumer, Jobs, Queue
from balagh.processing.maintenance import expire_drafts, purge_old_drafts
from balagh.processing.runtime import Runtime
from balagh.processing.telegram_ops import manage
from balagh.staff.bootstrap import Admin, create_admin


def test_web_build_routes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "index.html").write_text("<title>Balagh</title>")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app.js").write_text("const loaded = true")
    monkeypatch.setenv("WEB_DIST_DIR", str(tmp_path))
    with TestClient(app) as client:
        for path in ("/", "/staff", "/staff/reports/example"):
            response = client.get(path)
            assert response.text == "<title>Balagh</title>"
            assert response.headers["cache-control"] == "no-store"
        assert client.get("/assets/app.js").text == "const loaded = true"
        assert client.get("/assets/missing.js").status_code == 404
        assert client.get("/api/v1/missing").status_code == 404
        assert client.post("/telegram/webhook").status_code == 503


def test_production_permissions_and_bootstrap(
    postgres: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    with psycopg.connect(make_conninfo(**postgres)) as connection:
        connection.execute("CREATE ROLE pilot_migrator LOGIN CREATEROLE")
        connection.execute("ALTER DATABASE postgres OWNER TO pilot_migrator")
    migrator = {**postgres, "user": "pilot_migrator"}
    run_migration(migrator, "upgrade", "0003")
    monkeypatch.setenv("PROCESSING_DATABASE_URL", make_conninfo(**postgres))
    with TestClient(app) as client:
        assert client.get("/api/v1/ready").status_code == 503
    run_migration(migrator, "upgrade", "0004")
    run_migration(migrator, "downgrade", "0003")
    run_migration(migrator, "upgrade", "0004")
    with TestClient(app) as client:
        assert client.get("/api/v1/ready").status_code == 200
    run_migration(migrator, "upgrade", "0005")
    run_migration(migrator, "downgrade", "0004")
    run_migration(migrator, "upgrade", "0005")
    with psycopg.connect(make_conninfo(**postgres)) as connection:
        connection.execute("CREATE ROLE api_login LOGIN IN ROLE balagh_api")
        connection.execute("CREATE ROLE worker_login LOGIN IN ROLE balagh_worker")
        connection.execute("CREATE SCHEMA storage")
        connection.execute("""
            CREATE TABLE storage.buckets (
                id text PRIMARY KEY, public boolean, file_size_limit bigint,
                allowed_mime_types text[]
            )
            """)
        assert connection.execute(
            """
            SELECT metadata->>'direction' FROM audit_logs WHERE metadata->>'revision'='0004'
            ORDER BY created_at
            """
        ).fetchall() == [("upgrade",), ("downgrade",), ("upgrade",)]
        assert connection.execute(
            """
            SELECT metadata->>'direction',metadata->>'database_role' FROM audit_logs
            WHERE metadata->>'revision'='0005' ORDER BY created_at
            """
        ).fetchall() == [
            ("upgrade", "pilot_migrator"),
            ("downgrade", "pilot_migrator"),
            ("upgrade", "pilot_migrator"),
        ]

    admin_dsn = make_conninfo(**postgres)
    inventory = inspect(admin_dsn)
    assert inventory["read_only"] is True
    assert inventory["alembic_revisions"] == [{"version_num": "0005"}]
    api_dsn = make_conninfo(admin_dsn, user="api_login")
    worker_dsn = make_conninfo(admin_dsn, user="worker_login")
    pilot = Pilot(
        code="pilot",
        name="Test municipality",
        categories={
            slug: Category(
                name=slug,
                review_target_hours=24,
                resolution_target_hours=48,
                departments=["Test department"],
            )
            for slug in CATEGORIES
        },
    )
    database = Database(admin_dsn)
    tenant = asyncio.run(bootstrap(database, pilot, "tester"))
    assert asyncio.run(bootstrap(database, pilot, "tester")) == tenant
    with pytest.raises(ValueError, match="existing municipality"):
        asyncio.run(bootstrap(database, pilot.model_copy(update={"name": "Different"}), "tester"))
    assert asyncio.run(set_analysis(database, pilot.code, "tester", True)) == tenant
    asyncio.run(
        create_admin(
            database,
            Admin(municipality_id=tenant, username="tester", name="Pilot tester"),
            "local password fixture",
        )
    )
    other_tenant = asyncio.run(
        bootstrap(database, pilot.model_copy(update={"code": "other-pilot"}), "tester")
    )
    asyncio.run(
        create_admin(
            database,
            Admin(municipality_id=other_tenant, username="other-admin", name="Other pilot"),
            "local password fixture",
        )
    )

    adapters = LocalAdapters()
    web_database, worker_database = Database(api_dsn), Database(worker_dsn)
    jobs = Jobs(worker_database)
    runtime = Runtime(
        Intake(web_database, Jobs(web_database), adapters, adapters, FixtureASR(), tenant),
        Consumer(jobs, adapters, adapters, FixtureVision()),
    )
    monkeypatch.setattr("balagh.main.build_runtime", lambda *_: runtime)
    for key, value in {
        "PROCESSING_DATABASE_URL": api_dsn,
        "DURABLE_PROCESSING_ENABLED": "true",
        "TELEGRAM_WEBHOOK_SECRET": "fixture-webhook-secret",
        "TELEGRAM_ALLOWED_USER_IDS": "42",
        "STAFF_REVIEW_ENABLED": "true",
        "ALLOWED_ORIGINS": "https://testserver",
        "SESSION_SECRET": "a" * 32,
    }.items():
        monkeypatch.setenv(key, value)
    with TestClient(app, base_url="https://testserver") as client:
        # This fixture intentionally holds at 0005. Current intake requires the release head.
        assert client.get("/api/v1/ready").status_code == 503
        assert post(client, 1, sender=111, text="/start") == {"ok": True}
        open_draft(client)
        post(client, 4, text="توجد حفرة في الشارع")
        post(client, 5, photo=[{"file_id": "image"}])
        media_step = post(client, 6, text="/start")
        post(client, 7, button=action(media_step, "done"))
        summary = post(client, 8, location={"latitude": 31.51, "longitude": 35.12})
        confirm = action(summary, "submit:")
        saved = post(client, 9, button=confirm)["text"]
        assert "تم حفظ البلاغ" in saved and "BLG-" in saved
        assert post(client, 9, button=confirm) == {"ok": True}

        async def run_jobs() -> None:
            health = await jobs.notification_health()
            assert health["due_count"] == 1 and health["dead_count"] == 0
            await jobs.recover()
            await jobs.reconcile_images()
            await expire_drafts(worker_database)
            await purge_old_drafts(worker_database, adapters)
            assert await runtime.consumer.process_one(Queue.NOTIFICATION)
            assert (await jobs.notification_health())["due_count"] == 0

        asyncio.run(run_jobs())
        assert len(adapters.deliveries) == 1
        assert (
            next(word for word in saved.split() if word.startswith("BLG-"))
            in adapters.deliveries[0][1]
        )
        origin = {"Origin": "https://testserver"}
        login = client.post(
            "/api/v1/auth/staff/login",
            headers=origin,
            json={"username": "tester", "password": "local password fixture"},
        )
        assert login.status_code == 200
        csrf = {**origin, "X-CSRF-Token": login.json()["csrf_token"]}
        rows = client.get("/api/v1/staff/reports")
        assert rows.status_code == 200
        report_id = rows.json()[0]["id"]
        detail_url = f"/api/v1/staff/reports/{report_id}"
        detail = client.get(detail_url)
        assert detail.status_code == 200
        attachment = detail.json()["attachments"][0]
        assert attachment["image_description"] is None

        async def analyze() -> None:
            assert await runtime.consumer.process_one(Queue.IMAGE)
            assert await Analysis(jobs).reconcile() == 1
            assert await Analysis(jobs).process_one()

        asyncio.run(analyze())
        assert client.get(detail_url).json()["attachments"][0]["image_description"]
        open_draft(client, offset=100)
        post(client, 104, text="توجد حفرة أخرى في الشارع")
        media_step = post(client, 105, text="/start")
        post(client, 106, button=action(media_step, "skip:"))
        summary = post(client, 107, location={"latitude": 31.51, "longitude": 35.12})
        post(client, 108, button=action(summary, "submit:"))
        reports = client.get("/api/v1/staff/reports").json()
        text_report = next(report for report in reports if report["id"] != report_id)
        assert client.get(f"/api/v1/staff/reports/{text_report['id']}").json()["attachments"] == []
        suggestions = client.get(f"/api/v1/staff/reports/{report_id}/suggestions")
        assert suggestions.status_code == 200
        priority = next(s for s in suggestions.json() if s["suggestion_type"] == "PRIORITY")
        applied = client.post(
            f"/api/v1/staff/suggestions/{priority['id']}/apply", json={}, headers=csrf
        )
        assert applied.status_code == 200, applied.text
        assert client.post("/api/v1/auth/logout", headers=csrf).status_code == 204
        assert client.get(detail_url).status_code == 401
        assert (
            client.get(f"/api/v1/reports/{report_id}/media/{attachment['id']}/url").status_code
            == 401
        )
        outside = client.post(
            "/api/v1/auth/staff/login",
            headers=origin,
            json={"username": "other-admin", "password": "local password fixture"},
        )
        assert outside.status_code == 200
        assert client.get(detail_url).status_code == 404
        assert (
            client.get(f"/api/v1/reports/{report_id}/media/{attachment['id']}/url").status_code
            == 404
        )
    for dsn, statement, error in (
        (
            api_dsn,
            "UPDATE notification_jobs SET status='DEAD'",
            psycopg.errors.InsufficientPrivilege,
        ),
        (api_dsn, "DELETE FROM audit_logs", psycopg.errors.InsufficientPrivilege),
        (
            api_dsn,
            "UPDATE image_analyses SET description='changed'",
            psycopg.errors.InsufficientPrivilege,
        ),
        (api_dsn, "SELECT model FROM image_analyses", psycopg.errors.InsufficientPrivilege),
        (
            api_dsn,
            "INSERT INTO audit_logs (actor_type,action,entity_type) "
            "VALUES ('DEPLOYER','MIGRATION_APPLIED','MIGRATION')",
            psycopg.errors.InsufficientPrivilege,
        ),
        (
            worker_dsn,
            "SELECT password_hash FROM staff_accounts",
            psycopg.errors.InsufficientPrivilege,
        ),
        (
            worker_dsn,
            "UPDATE reports SET description='changed'",
            psycopg.errors.InsufficientPrivilege,
        ),
        (worker_dsn, "UPDATE reports SET id=id", psycopg.errors.InsufficientPrivilege),
        (
            worker_dsn,
            "UPDATE alembic_version SET version_num='0003'",
            psycopg.errors.InsufficientPrivilege,
        ),
    ):
        with (
            psycopg.connect(dsn, autocommit=True) as connection,
            pytest.raises(error),
        ):
            connection.execute(statement)
    assert isinstance(tenant, UUID)


def test_preflight_requires_the_named_pooler_and_verified_tls() -> None:
    ref = "abcdefghijklmnopqrst"
    dsn = (
        f"postgresql+psycopg://postgres.{ref}@aws-0-region.pooler.supabase.com:5432/postgres"
        "?sslmode=verify-full&sslrootcert=/tmp/pilot-ca.crt"
    )
    assert target_dsn(dsn, ref).startswith("postgresql://")
    with pytest.raises(ValueError):
        target_dsn(dsn.replace("verify-full", "require"), ref)
    with pytest.raises(ValueError):
        target_dsn(dsn, "zyxwvutsrqponmlkjihg")


def test_telegram_cutover_preserves_pending_updates() -> None:
    public_url = "https://example.test/telegram/webhook"
    current = ""
    writes = []

    def telegram(request: http.Request) -> http.Response:
        import json

        nonlocal current
        method = request.url.path.rsplit("/", 1)[-1]
        if method == "getMe":
            result: object = {"username": "pilot_bot"}
        elif method == "getWebhookInfo":
            result = {"url": current, "pending_update_count": 2}
        else:
            payload = json.loads(request.content)
            assert payload["drop_pending_updates"] is False
            if method == "setWebhook":
                assert payload["allowed_updates"] == ["message", "callback_query"]
                assert payload["secret_token"] == "fixture"
            writes.append(method)
            current = payload.get("url", "")
            result = True
        return http.Response(200, json={"ok": True, "result": result})

    async def run() -> None:
        nonlocal current
        async with http.AsyncClient(transport=http.MockTransport(telegram)) as client:
            current = "https://another.test/private"
            with pytest.raises(ValueError, match="expected previous"):
                await manage(client, "1:mock", "pilot_bot", "set", public_url, "", "fixture")
            assert not writes
            current = ""
            result = await manage(client, "1:mock", "pilot_bot", "set", public_url, "", "fixture")
            assert result["matches_target"] and result["pending_updates"] == 2
            result = await manage(client, "1:mock", "pilot_bot", "rollback", public_url, "", "")
            assert not result["webhook_configured"]
            assert writes == ["setWebhook", "deleteWebhook"]

    asyncio.run(run())
