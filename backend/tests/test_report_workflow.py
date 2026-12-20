import asyncio
from uuid import UUID

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo
from test_database_baseline import migrate, run_migration
from test_durable_processing import LocalAdapters, action, open_draft, post, seed

from balagh.main import app
from balagh.processing.adapters import DisabledVision, FixtureASR
from balagh.processing.database import Database
from balagh.processing.intake import Intake
from balagh.processing.jobs import Consumer, Jobs, Queue
from balagh.processing.maintenance import close_unanswered_reports
from balagh.processing.runtime import Runtime
from balagh.staff.auth import PASSWORDS


def test_report_workflow_uses_runtime_roles_and_durable_notifications(
    postgres: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    run_migration(postgres, "upgrade", "0006")
    run_migration(postgres, "downgrade", "0005")
    run_migration(postgres, "upgrade", "head")
    tenant = seed(postgres)
    owner_dsn = make_conninfo(**postgres)
    with psycopg.connect(owner_dsn) as conn:
        conn.execute("CREATE ROLE api_login LOGIN IN ROLE balagh_api")
        conn.execute("CREATE ROLE worker_login LOGIN IN ROLE balagh_worker")
        row = conn.execute(
            "INSERT INTO departments (municipality_id,name) VALUES (%s,'Roads') RETURNING id",
            (tenant,),
        ).fetchone()
        assert row is not None
        department: UUID = row[0]
        conn.execute(
            """INSERT INTO category_department_mappings (municipality_id,category_id,department_id)
               SELECT municipality_id,id,%s FROM issue_categories WHERE municipality_id=%s""",
            (department, tenant),
        )
        digest = PASSWORDS.hash("fixture password")
        conn.execute(
            """INSERT INTO staff_accounts (municipality_id,username,full_name,password_hash,role)
               VALUES (%s,'admin','Admin',%s,'ADMIN')""",
            (tenant, digest),
        )
        row = conn.execute(
            """INSERT INTO staff_accounts (municipality_id,username,full_name,password_hash,role,
                department_id) VALUES (%s,'employee','Employee',%s,'EMPLOYEE',%s) RETURNING id""",
            (tenant, digest, department),
        ).fetchone()
        assert row is not None
        employee_id = str(row[0])
        conn.execute(
            """INSERT INTO staff_accounts (municipality_id,username,full_name,password_hash,role,
            department_id) VALUES (%s,'head','Head',%s,'HEAD',%s)""",
            (tenant, digest, department),
        )
        other = conn.execute(
            """INSERT INTO staff_accounts (municipality_id,username,full_name,password_hash,role,
            department_id) VALUES (%s,'alternate','Alternate',%s,'EMPLOYEE',%s) RETURNING id""",
            (tenant, digest, department),
        ).fetchone()
        assert other
        conn.execute("UPDATE issue_categories SET requires_evidence=true")

    api_dsn = make_conninfo(owner_dsn, user="api_login")
    web_db = Database(api_dsn)
    worker_db = Database(make_conninfo(owner_dsn, user="worker_login"))
    adapters = LocalAdapters()
    consumer = Consumer(Jobs(worker_db), adapters, adapters, DisabledVision())
    runtime = Runtime(
        Intake(
            web_db,
            Jobs(web_db),
            adapters,
            adapters,
            FixtureASR(),
            tenant,
            report_workflow_enabled=True,
            tracking_origin="https://testserver",
        ),
        consumer,
    )
    monkeypatch.setattr("balagh.main.build_runtime", lambda *_: runtime)
    for key, value in {
        "PROCESSING_DATABASE_URL": api_dsn,
        "DURABLE_PROCESSING_ENABLED": "true",
        "TELEGRAM_WEBHOOK_SECRET": "fixture-webhook-secret",
        "STAFF_REVIEW_ENABLED": "true",
        "ALLOWED_ORIGINS": "https://testserver",
        "SESSION_SECRET": "x" * 32,
        "REPORT_WORKFLOW_ENABLED": "true",
        "CITIZEN_LIFECYCLE_ENABLED": "true",
        "SUPABASE_URL": "https://fixture.invalid",
        "SUPABASE_SECRET_KEY": "fixture",
        "PRIVATE_MEDIA_BUCKET": "fixture",
    }.items():
        monkeypatch.setenv(key, value)

    monkeypatch.setattr("balagh.staff.workflow.SupabaseStorage", lambda *_: adapters)
    origin = {"Origin": "https://testserver"}
    with TestClient(app, base_url="https://testserver") as client:
        assert client.get("/api/v1/ready").status_code == 200

        def login(username: str) -> dict[str, str]:
            response = client.post(
                "/api/v1/auth/staff/login",
                headers=origin,
                json={"username": username, "password": "fixture password"},
            )
            assert response.status_code == 200
            return {**origin, "X-CSRF-Token": response.json()["csrf_token"]}

        def submit_report(offset: int, *, unclear: bool = False) -> None:
            open_draft(client, offset=offset)
            if unclear:
                media = post(client, offset + 4, text="توجد حفرة كبيرة في طريق المدرسة")
            else:
                voice = post(client, offset + 4, voice={"file_id": "voice", "duration": 3})
                post(client, 101, button=action(voice, "editvoice:"))
                corrected = post(client, 102, text="حفرة في الطريق قرب المكتبة")
                media = post(client, 103, button=action(corrected, "voice:"))
            post(client, offset + 5, button=action(media, "skip:"))
            if unclear:
                post(client, offset + 6, text="لا أعرف")
                summary = post(client, offset + 7, text="غير معروف")
            else:
                summary = post(client, offset + 7, location={"latitude": 31.5, "longitude": 35.1})
            assert "BLG-" in post(client, offset + 8, button=action(summary, "submit:"))["text"]

        submit_report(0)
        admin = login("admin")
        report = client.get("/api/v1/staff/reports").json()[0]
        path = f"/api/v1/staff/reports/{report['id']}"
        reference = report["reference"]
        submitted = client.get(path).json()
        assert submitted["input_method"] == "VOICE"
        assert submitted["description"] == "حفرة في الطريق قرب المكتبة"

        def move(name: str, version: int, headers: dict[str, str], **fields: object) -> int:
            result = client.post(
                f"{path}/transitions",
                headers=headers,
                json={"action": name, "version": version, **fields},
            )
            assert result.status_code == 200, result.text
            assert result.json()["version"] == version + 1
            return version + 1

        assert (
            client.post(
                f"{path}/transitions", headers=origin, json={"action": "review", "version": 1}
            ).status_code
            == 403
        )
        # Restricted API login, no analysis needed to set an official priority.
        manual = {"version": 1, "priority": "HIGH", "reason": "Busy road"}
        priority = client.post(path + "/priority", headers=admin, json=manual)
        assert priority.status_code == 200
        assert client.get(path).json()["priority"] == "HIGH"
        version = move("review", priority.json()["version"], admin)
        version = move("ask_information", version, admin, reason="اذكر أقرب مدرسة.")
        post(client, 9, sender=99, text="/start")
        assert "لا يوجد" in post(client, 10, sender=99, text=f"/info {reference}")["text"]
        assert "مدرسة" in post(client, 11, text=f"/info {reference}")["text"]
        for n in range(3):
            assert f"{n + 1}/3" in post(client, 501 + n, photo=[{"file_id": "image"}])["text"]
        assert "لم تُرفق" in post(client, 504, photo=[{"file_id": "image"}])["text"]
        with_photos = client.get(path).json()
        assert with_photos["status"] == "NEEDS_INFORMATION"
        assert len(with_photos["attachments"]) == 3
        assert "حُفظت" in post(client, 12, text="قرب مدرسة البلدية")["text"]
        assert post(client, 12, text="قرب مدرسة البلدية") == {"ok": True}
        assert (
            client.post(
                f"{path}/transitions", headers=admin, json={"action": "review", "version": version}
            ).status_code
            == 409
        )
        version = move("review", version + 1, admin)
        version = move("accept", version, admin, department_id=str(department))
        initial = client.get(path).json()
        assert initial["current_employee_id"] is None
        assert initial["assignments"][0]["department"] == "Roads"
        assert initial["assignments"][0]["employee"] is None
        assert initial["resolution_due_at"]
        assert {row["id"] for row in client.get(f"{path}/workflow").json()["employees"]} == {
            employee_id,
            str(other[0]),
        }
        head = login("head")
        assigned = client.post(
            f"{path}/assignments",
            headers=head,
            json={"version": version, "employee_id": str(other[0])},
        )
        assert assigned.status_code == 200
        assigned = client.post(
            f"{path}/assignments",
            headers=head,
            json={
                "version": assigned.json()["version"],
                "employee_id": employee_id,
                "reason": "Shift change",
            },
        )
        assert assigned.status_code == 200
        version = assigned.json()["version"]
        old_employee = login("alternate")
        assert (
            client.post(
                f"{path}/transitions",
                headers=old_employee,
                json={"action": "ask_information", "reason": "Who?", "version": version},
            ).status_code
            == 404
        )
        employee = login("employee")
        for offset, state in [(13, "ACCEPTED"), (16, "IN_PROGRESS")]:
            if state == "IN_PROGRESS":
                version = move("start_work", version, employee)
            assert "ask_information" in client.get(f"{path}/workflow").json()["actions"]
            with psycopg.connect(owner_dsn) as conn:
                before = conn.execute(
                    "SELECT review_due_at, resolution_due_at FROM reports WHERE id=%s",
                    (report["id"],),
                ).fetchone()
            version = move("ask_information", version, employee, reason="ما لون الباب؟")
            assert client.get(path).json()["status"] == "NEEDS_INFORMATION"
            if state == "ACCEPTED":
                admin = login("admin")
                edit = {
                    "department_id": str(department),
                    "full_name": "Employee",
                    "is_active": False,
                }
                account = f"/api/v1/staff/admin/accounts/{employee_id}"
                assert client.patch(account, headers=admin, json=edit).status_code == 409
                for replacement in (str(other[0]), employee_id):
                    change = client.post(
                        f"{path}/assignments",
                        headers=admin,
                        json={"employee_id": replacement, "reason": "Rotation", "version": version},
                    )
                    assert change.status_code == 200
                    version = change.json()["version"]
                    assert client.get(path).json()["status"] == "NEEDS_INFORMATION"
                employee = login("employee")
            assert "الباب" in post(client, offset, text=f"/info {reference}")["text"]
            assert "الموظف" in post(client, offset + 1, text="أزرق")["text"]
            assert post(client, offset + 1, text="أزرق") == {"ok": True}
            version += 1
            detail = client.get(path).json()
            assert detail["status"] == state and detail["current_employee_id"] == employee_id
            assert len(detail["assignments"]) == 5
            with psycopg.connect(owner_dsn) as conn:
                after = conn.execute(
                    "SELECT review_due_at,resolution_due_at,information_due_at "
                    "FROM reports WHERE id=%s",
                    (report["id"],),
                ).fetchone()
            assert (
                before
                and after
                and before[0] == after[0]
                and after[1] > before[1]
                and after[2] is None
            )
        assert (
            client.post(
                f"{path}/transitions",
                headers=employee,
                json={"action": "resolve", "version": version, "reason": "no evidence"},
            ).status_code
            == 409
        )
        for position in ("before", "after"):
            assert (
                client.post(
                    f"{path}/evidence/{position}", headers=employee, content=adapters.files["image"]
                ).status_code
                == 204
            )
        version = move("resolve", version, employee, reason="Private resolution note.")
        assert (
            client.post(
                f"{path}/transitions",
                headers=employee,
                json={"action": "verify", "version": version, "reason": "ok"},
            ).status_code
            == 403
        )
        track = post(client, 20, text="/track")
        token = track["reply_markup"]["inline_keyboard"][0][0]["url"].split("#t=")[1]
        assert (
            client.post(
                "/api/v1/citizen/exchange", headers=origin, json={"token": token}
            ).status_code
            == 204
        )
        citizen = f"/api/v1/citizen/reports/{report['id']}"
        assert (
            client.post(
                citizen + "/reopen", headers=origin, json={"reason": "Still damaged"}
            ).status_code
            == 204
        )
        head = login("head")
        options = client.get(f"{path}/workflow").json()
        pending = options["pending_reopen"]
        assert not options["actions"]
        assert (
            client.post(
                path + "/transitions",
                headers=head,
                json={"action": "return_to_work", "version": version, "reason": "Stale form"},
            ).status_code
            == 409
        )
        reopened = client.post(
            f"{path}/reopen/{pending['id']}",
            headers=head,
            json={"version": version, "approve": True, "reason": "Inspect again"},
        )
        assert reopened.status_code == 200
        version = move("resolve", reopened.json()["version"], head, reason="Private second note.")
        version = move(
            "verify", version, head, reason="Private verification note.", public_summary="Fixed"
        )
        assert client.get(path).json()["status"] == "CLOSED"
        public = client.get(citizen)
        assert public.json()["resolution"] == "Fixed" and "Private" not in public.text
        assert (
            client.post(citizen + "/feedback", headers=origin, json={"rating": 5}).status_code
            == 204
        )
        admin = login("admin")
        assert client.patch(account, headers=admin, json=edit).status_code == 204
        assert (
            client.post(
                f"{path}/transitions",
                headers=admin,
                json={"version": version, "action": "reopen_closed", "reason": "Correction"},
            ).status_code
            == 409
        )
        assert not client.get(path + "/workflow").json()["can_set_priority"]
        manual.update(version=version, priority="MEDIUM")
        assert client.post(path + "/priority", headers=admin, json=manual).status_code == 409
        assert [e["id"] for e in client.get(path + "/workflow").json()["replacements"]] == [
            str(other[0])
        ]
        move("reopen_closed", version, admin, reason="Correction", replacement_id=str(other[0]))
        assert client.get(path).json()["current_employee_id"] == str(other[0])
        submit_report(40, unclear=True)

    with psycopg.connect(owner_dsn) as conn:
        conn.execute(
            "UPDATE reports SET information_due_at=now()-interval '1 second' "
            "WHERE status='NEEDS_INFORMATION'"
        )
    assert asyncio.run(close_unanswered_reports(worker_db)) == 1
    assert asyncio.run(close_unanswered_reports(worker_db)) == 0

    async def drain() -> None:
        while await consumer.process_one(Queue.NOTIFICATION):
            pass

    asyncio.run(drain())
    assert any("/info" in message and reference in message for _, message in adapters.deliveries)
    assert all("Private" not in message for _, message in adapters.deliveries)
    assert sum("وصل ردك" in message for _, message in adapters.deliveries) == 2
    assert sum("تم قبول البلاغ" in message for _, message in adapters.deliveries) == 1
    with psycopg.connect(owner_dsn) as conn:
        assert conn.execute("SELECT count(*) FROM report_assignments").fetchone() == (6,)
        assert conn.execute(
            "SELECT count(*) FROM audit_logs WHERE action='AUTO_CLOSED'"
        ).fetchone() == (1,)
        assert conn.execute(
            "SELECT closure_type FROM reports WHERE closure_type='NO_RESPONSE'"
        ).fetchone() == ("NO_RESPONSE",)
        assert conn.execute(
            "SELECT count(*) FROM notification_jobs WHERE status<>'SENT'"
        ).fetchone() == (0,)
    assert migrate(postgres, "downgrade", "0005").returncode != 0
