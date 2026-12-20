import asyncio
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo
from test_analysis import seed_report
from test_database_baseline import new_id
from test_staff import ORIGIN, PASSWORD, QUEUE, login, setup_staff

from balagh.analysis.contracts import FixtureModel, Result, Snapshot, Suggestion
from balagh.analysis.service import Analysis
from balagh.main import app
from balagh.processing.jobs import Jobs
from balagh.staff.auth import PASSWORDS
from balagh.staff.bootstrap import Admin, create_admin


class CriticalFixture(FixtureModel):
    async def priority(self, snapshot: Snapshot) -> Result:
        return Result(
            provider="fixture",
            model="critical-case",
            suggestions=[
                Suggestion(
                    kind="PRIORITY",
                    value="CRITICAL",
                    reason="fixture evidence",
                    evidence=["description"],
                    uncertainty="HIGH",
                )
            ],
        )


def test_review_decisions_audit_and_reanalysis(
    postgres: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = setup_staff(postgres, monkeypatch)
    monkeypatch.setenv("REPORT_WORKFLOW_ENABLED", "true")
    monkeypatch.setenv("REPORT_ANALYSIS_ENABLED", "true")
    monkeypatch.setenv("USE_FIXTURE_ADAPTERS", "true")
    dsn = make_conninfo(**postgres)
    with psycopg.connect(dsn) as connection:
        tenant, report = seed_report(connection)
        dept = new_id(
            connection,
            """
            INSERT INTO departments(municipality_id,name) VALUES (%s,'Works') RETURNING id
            """,
            (tenant,),
        )
        employee = new_id(
            connection,
            """
            INSERT INTO staff_accounts
                (municipality_id,username,full_name,password_hash,role,department_id)
            VALUES (%s,'field','Field',%s,'EMPLOYEE',%s) RETURNING id
            """,
            (tenant, PASSWORDS.hash(PASSWORD), dept),
        )
        connection.execute(
            """
            INSERT INTO staff_accounts
                (municipality_id,username,full_name,password_hash,role,department_id)
            VALUES (%s,'head','Head',%s,'HEAD',%s)
            """,
            (tenant, PASSWORDS.hash(PASSWORD), dept),
        )
        connection.execute(
            """
            INSERT INTO issue_categories
                (municipality_id,name,slug,review_target_hours,resolution_target_hours)
            VALUES (%s,'مياه','alternate',24,48)
            """,
            (tenant,),
        )
        connection.execute(
            "UPDATE reports SET current_employee_id=%s,current_department_id=%s WHERE id=%s",
            (employee, dept, report),
        )
    asyncio.run(
        create_admin(
            database,
            Admin(municipality_id=tenant, username="admin", name="Administrator"),
            PASSWORD,
        )
    )
    service = Analysis(Jobs(database), CriticalFixture())

    async def initial_run() -> None:
        assert await service.reconcile() == 1
        assert await service.process_one()

    asyncio.run(initial_run())
    report_url = f"{QUEUE}/{report}"
    with TestClient(app, base_url=ORIGIN) as client:
        headers = {"Origin": ORIGIN, "X-CSRF-Token": login(client, "field")}
        items = {
            item["suggestion_type"]: item for item in client.get(f"{report_url}/suggestions").json()
        }
        review_queue = QUEUE + "?view=priority_review"
        assert client.get(review_queue).status_code == 403
        assert "suggested_priority" not in client.get(QUEUE).json()[0]
        critical = items["PRIORITY"]
        priority_path = f"/api/v1/staff/suggestions/{critical['id']}"
        location_path = f"/api/v1/staff/suggestions/{items['LOCATION']['id']}"
        category_path = f"/api/v1/staff/suggestions/{items['CATEGORY_CHECK']['id']}"
        assert not critical["can_dismiss"] and not critical["can_apply"]
        assert client.post(priority_path + "/apply", headers=headers, json={}).status_code == 403
        assert client.post(priority_path + "/dismiss", headers=headers, json={}).status_code == 403
        assert client.post(location_path + "/apply", headers=headers, json={}).status_code == 403
        location_before = client.get(report_url).json()
        assert client.post(location_path + "/dismiss", headers=headers, json={}).status_code == 200
        assert client.get(report_url).json() == location_before
        manual_path = report_url + "/priority"
        options = client.get(report_url + "/workflow").json()
        assert not options["can_set_priority"]
        change = {"priority": "HIGH", "version": options["version"], "reason": "Road blocked"}
        assert client.post(manual_path, headers=headers, json=change).status_code == 403
        headers["X-CSRF-Token"] = login(client, "head")
        flagged = client.get(review_queue).json()
        assert len(flagged) == 1 and flagged[0]["suggested_priority"] == "CRITICAL"
        assert flagged[0]["priority"] is None
        assert client.get(QUEUE + "?view=critical").json() == []
        assert "suggested_priority" not in client.get(QUEUE + "/export").json()[0]
        with psycopg.connect(dsn) as connection:
            connection.execute("""
                ALTER TABLE audit_logs ADD CONSTRAINT test_block_ai
                CHECK (action <> 'SUGGESTION_APPLIED')
                """)
        assert client.post(priority_path + "/apply", headers=headers, json={}).status_code == 503
        with psycopg.connect(dsn) as connection:
            assert connection.execute("SELECT priority FROM reports").fetchone() == (None,)
            assert connection.execute("""
                SELECT status FROM ai_suggestions WHERE suggestion_type='PRIORITY'
                """).fetchone() == ("PENDING",)
            connection.execute("ALTER TABLE audit_logs DROP CONSTRAINT test_block_ai")

        def apply() -> int:
            return client.post(
                priority_path + "/apply",
                headers=headers,
                json={
                    "reason": "synthetic assessment",
                },
            ).status_code

        with ThreadPoolExecutor(max_workers=2) as workers:
            assert sorted(
                future.result() for future in [workers.submit(apply) for _ in range(2)]
            ) == [
                200,
                409,
            ]
        assert client.get(QUEUE).json()[0]["priority"] == "CRITICAL"
        assert client.get(review_queue).json() == []
        idempotency = {**headers, "Idempotency-Key": str(uuid4())}
        path = f"{report_url}/reanalyze"

        def rerun() -> tuple[int, object]:
            response = client.post(path, headers=idempotency)
            return response.status_code, response.json()

        with ThreadPoolExecutor(max_workers=2) as workers:
            replay = [future.result() for future in [workers.submit(rerun) for _ in range(2)]]
        assert replay[0][0] == 202 and replay[0] == replay[1]
        assert (
            client.post(
                path,
                headers={
                    **headers,
                    "Idempotency-Key": str(uuid4()),
                },
            ).status_code
            == 409
        )
        assert client.post(category_path + "/apply", headers=headers, json={}).status_code == 409
        assert asyncio.run(service.process_one())
        history = client.get(f"{report_url}/analysis").json()["analyses"]
        assert [item["analysis_version"] for item in history] == [2, 1]
        old = client.get(f"{report_url}/suggestions?version=1").json()
        assert {item["decision"] for item in old} >= {"APPLIED", "DISMISSED"}
        assert all(not item["can_apply"] and not item["can_dismiss"] for item in old)

    with psycopg.connect(dsn) as connection:
        assert connection.execute(
            "SELECT status,priority,current_employee_id FROM reports"
        ).fetchone() == ("SUBMITTED", "CRITICAL", employee)
        assert connection.execute("""
            SELECT previous_value,new_value FROM ai_suggestion_decisions WHERE decision='APPLIED'
            """).fetchall() == [(None, "CRITICAL")]
        assert connection.execute("SELECT count(*) FROM notification_jobs").fetchone() == (0,)

    # The newer assessment can be dismissed without clearing the existing priority.
    with TestClient(app, base_url=ORIGIN) as client:
        headers = {"Origin": ORIGIN, "X-CSRF-Token": login(client, "head")}
        options = client.get(report_url + "/workflow").json()
        assert options["can_set_priority"] and options["priority"] == "CRITICAL"
        change["version"] = options["version"]
        suggestions = client.get(report_url + "/suggestions").json()
        priority = next(s for s in suggestions if s["suggestion_type"] == "PRIORITY")
        dismiss = f"/api/v1/staff/suggestions/{priority['id']}/dismiss"
        assert client.post(dismiss, headers=headers, json={}).status_code == 200
        assert client.get(report_url).json()["priority"] == "CRITICAL"
        assert client.post(manual_path, headers={"Origin": ORIGIN}, json=change).status_code == 403
        for invalid in ({"reason": "  "}, {"priority": "URGENT"}):
            response = client.post(manual_path, headers=headers, json={**change, **invalid})
            assert response.status_code == 422
        result = client.post(manual_path, headers=headers, json=change)
        assert result.status_code == 200
        assert result.json()["version"] == options["version"] + 1
        assert client.post(manual_path, headers=headers, json=change).status_code == 409
        assert client.get(report_url).json()["priority"] == "HIGH"
        assert client.get(QUEUE + "?view=critical").json() == []
        assert client.post(dismiss, headers=headers, json={}).status_code == 409
        archived = client.get(report_url + "/suggestions").json()
        prior = next(s for s in archived if s["suggestion_type"] == "PRIORITY")
        assert prior["previous_value"] == "CRITICAL" and prior["new_value"] is None
        with psycopg.connect(dsn) as connection:
            assert connection.execute(
                "SELECT metadata FROM audit_logs WHERE action='PRIORITY_CHANGED' AND entity_id=%s",
                (report,),
            ).fetchall() == [
                ({"previous_value": "CRITICAL", "new_value": "HIGH", "reason": "Road blocked"},)
            ]
            assert connection.execute("SELECT count(*) FROM notification_jobs").fetchone() == (0,)
        assert (
            client.post(path, headers={**headers, "Idempotency-Key": str(uuid4())}).status_code
            == 202
        )
        assert asyncio.run(service.process_one())
        change.update(priority="MEDIUM", version=result.json()["version"])
        assert client.post(manual_path, headers=headers, json=change).status_code == 200
        suggestions = client.get(report_url + "/suggestions").json()
        stale = next(s for s in suggestions if s["suggestion_type"] == "PRIORITY")
        assert stale["stale"] and not stale["can_apply"]
        assert client.get(review_queue).json() == []
        apply_path = f"/api/v1/staff/suggestions/{stale['id']}/apply"
        assert client.post(apply_path, headers=headers, json={}).status_code == 409
        assert client.get(report_url).json()["priority"] == "MEDIUM"

        # The synthetic report has no usable position. Only clarification can unblock acceptance.
        current = client.get(report_url + "/workflow").json()["version"]
        review = {"action": "review", "version": current}
        transition = client.post(report_url + "/transitions", headers=headers, json=review)
        assert transition.status_code == 200
        actions = client.get(report_url + "/workflow").json()["actions"]
        assert "accept" not in actions and "ask_information" in actions
