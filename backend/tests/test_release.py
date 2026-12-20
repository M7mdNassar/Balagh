"""Exercise the release API and indexer through non-owner database roles."""

import asyncio
from collections.abc import Iterator
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo
from test_database_baseline import run_migration
from test_durable_processing import seed

from balagh.knowledge.editions import index_one
from balagh.knowledge.model import VERSION
from balagh.knowledge.search import retrieve, sources_active
from balagh.main import app
from balagh.processing.database import Database
from balagh.staff.auth import PASSWORDS

Release = tuple[TestClient, Database, UUID, str]
VECTOR = "[" + ",".join(["1"] + ["0"] * 383) + "]"


class Model:
    def encode(self, text: str, *, query: bool) -> str:
        return VECTOR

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
        return list(asyncio.run(retrieve(db, tenant, VERSION, VECTOR, "المياه")))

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
        assert asyncio.run(index_one(db, Model(), VERSION))
        return doc

    from balagh.knowledge.staff_search import search_one

    internal = publish("INTERNAL")
    assert not lookup()
    result = client.post(path + "/search", json={"question": "المياه"})
    assert result.status_code == 202
    query = path + "/search/" + result.json()["id"]
    waiting = client.get(query).json()
    assert waiting["state"] == "PENDING" and waiting["delayed"]
    assert client.get(path + "?offset=1&limit=1").json() == []
    assert asyncio.run(search_one(db, Model(), VERSION))
    assert len(client.get(query).json()["hits"]) == 1
    assert client.post(f"{path}/{internal}/retire").status_code == 204
    assert not client.get(query).json()["hits"]
    assert client.post(f"{path}/{internal}/reactivate").status_code == 204
    assert not lookup()
    doc = publish("PUBLIC")
    assert len(lookup()) == 1
    assert asyncio.run(sources_active(db, tenant, [UUID(doc)]))
    assert (
        client.post(
            path, json={"title": "Copy", "visibility": "PUBLIC", "markdown": "# Guide\nالمياه"}
        ).status_code
        == 409
    )
    changed = publish("PUBLIC", doc, "معلومات المياه الجديدة")
    assert not asyncio.run(sources_active(db, tenant, [UUID(doc)]))
    assert len(lookup()) == 1
    assert client.post(f"{path}/{changed}/retire").status_code == 204
    assert not lookup()
    bad = publish("PUBLIC", content=" ")
    with psycopg.connect(owner) as conn:
        assert conn.execute(
            "SELECT state FROM knowledge_editions WHERE id=%s", (bad,)
        ).fetchone() == ("QUEUED",)


def reports(release: Release) -> list[str]:
    _, _, tenant, owner = release
    with psycopg.connect(owner) as conn:
        citizen = conn.execute(
            """INSERT INTO citizen_accounts(municipality_id,telegram_user_id)
            VALUES(%s,88) RETURNING id""",
            (tenant,),
        ).fetchone()
        assert citizen
        rows = conn.execute(
            """INSERT INTO reports (municipality_id,citizen_id,category_id,
            reference,description,input_method,status,latitude,longitude,received_at,client_nonce)
            SELECT %s,%s,id,'BLG-'||n,'مشكلة تسرب المياه','TEXT','UNDER_REVIEW',
            32,35,now()-(3-n)*interval '1 hour',gen_random_uuid()
            FROM issue_categories CROSS JOIN generate_series(1,3)n
            WHERE municipality_id=%s RETURNING id,reference""",
            (tenant, citizen[0], tenant),
        ).fetchall()
    return [str(r[0]) for r in sorted(rows, key=lambda r: r[1])]


def test_duplicates(release: Release) -> None:
    from balagh.duplicates import embed, scan

    client, db, _, owner = release
    first, second, last = reports(release)
    assert asyncio.run(scan(db))
    path = f"/api/v1/staff/reports/{last}/duplicates"
    result = client.get(path)
    assert result.status_code == 200, result.text
    assert len(result.json()["candidates"]) == 2
    assert result.json()["candidates"][0]["semantic"] is None
    controls = "/api/v1/staff/admin/ai"
    original = client.get(controls).json()["controls"]
    paused = dict(original, disabled=["semantic"])
    assert client.put(controls, json=dict(previous=original, updated=paused)).status_code == 204
    assert not asyncio.run(embed(db, Model()))
    assert client.put(controls, json=dict(previous=paused, updated=original)).status_code == 204
    for _ in range(3):
        assert asyncio.run(embed(db, Model()))
    assert client.get(path).json()["candidates"][0]["semantic"] == 1
    assert client.put(controls, json=dict(previous=original, updated=paused)).status_code == 204
    assert client.get(path).json()["candidates"][0]["semantic"] is None
    body = {"version": 1, "candidate_version": 1, "candidate": first, "reason": "Checked records"}
    assert client.post(path, json=dict(body, action="reject")).status_code == 204
    assert len(client.get(path).json()["candidates"]) == 1
    body.update(candidate=second, action="confirm")
    assert client.post(path, json=dict(body, version=3)).status_code == 409
    assert client.post(path, json=body).status_code == 204
    assert client.post(path, json=body).status_code == 409
    assert client.get(path).json()["links"][0]["id"] == second
    with psycopg.connect(owner) as conn:
        assert conn.execute("SELECT closure_type FROM reports WHERE id=%s", (last,)).fetchone() == (
            "DUPLICATE_LINKED",
        )
        assert conn.execute("SELECT count(*) FROM notification_jobs").fetchone() == (1,)


def test_duplicate_evidence(release: Release) -> None:
    from balagh.duplicates import embed, scan

    client, db, _, owner = release
    first, second, target = reports(release)
    path = f"/api/v1/staff/reports/{target}/duplicates"
    with psycopg.connect(owner) as conn:
        conn.execute(
            """UPDATE reports SET description='أنبوب مكسور',latitude=NULL,longitude=NULL
               WHERE id=%s""",
            (first,),
        )
        conn.execute(
            "UPDATE reports SET description='مُشكلة تسرّب المياه اليوم' WHERE id=%s", (second,)
        )
    basic = client.get(path).json()["candidates"]
    assert [r["id"] for r in basic] == [second]
    assert basic[0]["basis"] == "NEAR_TEXT" and basic[0]["semantic"] is None
    # Identical fixture vectors simulate a very high semantic false positive.
    for _ in range(3):
        assert asyncio.run(embed(db, Model()))
    candidates = client.get(path).json()["candidates"]
    assert [r["basis"] for r in candidates] == ["NEAR_TEXT", "MEANING_ONLY"]
    assert candidates[0]["id"] == second and candidates[1]["excerpt"] == "أنبوب مكسور"
    assert candidates[1]["semantic"] == 1
    while asyncio.run(scan(db)):
        pass
    with psycopg.connect(owner) as conn:
        snapshot = conn.execute(
            "SELECT candidates FROM report_embeddings WHERE report_id=%s", (target,)
        ).fetchone()
        assert snapshot and snapshot[0][1]["semantic_used"]
        assert "excerpt" not in snapshot[0][1] and "place" not in snapshot[0][1]
        conn.execute(
            "UPDATE reports SET latitude=33,longitude=35,"
            "description='مشكلة تسرب المياه' WHERE id=%s",
            (first,),
        )
    assert client.get(path).json()["candidates"][1]["basis"] == "DISTANT"


def test_metrics(release: Release) -> None:
    from datetime import date, timedelta

    client, _, tenant, owner = release
    report_ids = reports(release)
    path = "/api/v1/staff/analytics"
    today = date.today()
    dates = {"start": str(today - timedelta(days=2)), "end": str(today + timedelta(days=1))}
    response = client.post(path, json=dates)
    assert response.status_code == 200, response.text
    assert response.json()["results"]["report_statistics"] == [
        {"label": "UNDER_REVIEW", "reports": 3}
    ]
    flow = response.json()["results"]["daily_flow"]
    assert len(flow) == 4 and sum(r["reports"] for r in flow) == 3
    assert sum(r["resolved"] for r in flow) == 0
    queue = "/api/v1/staff/reports"
    assert len(client.get(queue, params={**dates, "state": "UNDER_REVIEW"}).json()) == 3
    assert client.get(queue, params={"end": dates["start"]}).json() == []
    assert client.get(queue, params={**dates, "category": str(uuid4())}).json() == []
    answer = client.post(path, json=dict(dates, question="كم عدد البلاغات؟"))
    assert list(answer.json()["results"]) == ["report_statistics"]
    assert client.post(path, json=dict(dates, question="All names")).json()["refused"]
    assert client.post(path, json=dict(dates, start="2001-01-01")).status_code == 422
    with psycopg.connect(owner) as conn:
        assert conn.execute(
            """SELECT count(*) FROM audit_logs WHERE municipality_id=%s
            AND entity_type='ANALYTICS'""",
            (tenant,),
        ).fetchone() == (3,)
    with psycopg.connect(owner) as conn:
        conn.execute(
            """UPDATE reports SET received_at=now()-interval '30 days',
            status='RESOLVED',resolved_at=now() WHERE id=%s""",
            (report_ids[0],),
        )
    flow = client.post(path, json=dates).json()["results"]["daily_flow"]
    assert sum(row["resolved"] for row in flow) == 1
    assert sum(row["reports"] for row in flow) == len(client.get(queue, params=dates).json()) == 2
    with psycopg.connect(owner) as conn:
        conn.execute(
            "UPDATE reports SET status='IN_PROGRESS',resolved_at=NULL WHERE id=%s", (report_ids[0],)
        )
    flow = client.post(path, json=dates).json()["results"]["daily_flow"]
    assert sum(row["resolved"] for row in flow) == 0


def test_hotspot_scope_and_threshold(release: Release) -> None:
    from datetime import date, timedelta

    client, _, tenant, owner = release
    reports(release)
    path = "/api/v1/staff/analytics"
    today = date.today()
    dates = dict(start=str(today - timedelta(days=2)), end=str(today + timedelta(days=1)))
    with psycopg.connect(owner) as conn:
        dept = conn.execute(
            "INSERT INTO departments(municipality_id,name) VALUES (%s,'Field') RETURNING id",
            (tenant,),
        ).fetchone()
        assert dept
        conn.execute(
            """UPDATE reports SET current_department_id=%s,latitude=32.1212,longitude=35.2544
               WHERE reference IN ('BLG-1','BLG-2')""",
            (dept[0],),
        )
        conn.execute("UPDATE reports SET latitude=32.119,longitude=35.25 WHERE reference='BLG-3'")
        for role in ("HEAD", "EMPLOYEE"):
            conn.execute(
                """INSERT INTO staff_accounts
                   (municipality_id,username,full_name,role,department_id,password_hash)
                   VALUES(%s,%s,'Test',%s,%s,%s)""",
                (tenant, "geo" + role.lower(), role, dept[0], PASSWORDS.hash("fixture password")),
            )
    expected = [{"label": "32.12, 35.25", "reports": 3}]
    assert client.post(path, json=dates).json()["results"]["geographic_aggregation"] == expected
    for filters in (
        dict(department=str(dept[0])),
        dict(category=str(tenant)),
        dict(start="2000-01-01", end="2000-01-02"),
    ):
        result = client.post(path, json={**dates, **filters}).json()
        assert result["results"]["geographic_aggregation"] == []
    sign_in(client, "geohead")
    assert client.post(path, json=dates).json()["results"]["geographic_aggregation"] == []
    with psycopg.connect(owner) as conn:
        conn.execute(
            "UPDATE reports SET current_department_id=%s WHERE reference='BLG-3'", (dept[0],)
        )
    assert client.post(path, json=dates).json()["results"]["geographic_aggregation"] == expected
    sign_in(client, "geoemployee")
    assert client.post(path, json=dates).status_code == 403


def test_metric_selection(release: Release, monkeypatch: pytest.MonkeyPatch) -> None:
    from unittest.mock import AsyncMock

    from pydantic import SecretStr

    from balagh.processing.groq import Groq

    client, _, _, owner = release
    reports(release)
    path = "/api/v1/staff/analytics"
    query = {"question": "هل زادت البلاغات وهل تحسن وقت المراجعة؟"}
    stub = AsyncMock(return_value='{"tools":["date_range_comparison","response_comparison"]}')
    monkeypatch.setattr(Groq, "structured", stub)
    settings = app.state.settings
    monkeypatch.setattr(settings, "groq_api_key", SecretStr("fixture"))
    monkeypatch.setattr(settings, "groq_analytics_enabled", False)
    assert client.post(path + "/suggest", json=query).status_code == 404
    monkeypatch.setattr(settings, "groq_analytics_enabled", True)
    assert client.get(path + "/filters").json()["suggestions"]
    proposal = client.post(path + "/suggest", json=query)
    assert proposal.status_code == 200, proposal.text
    assert stub.await_args is not None
    assert stub.await_args.kwargs["content"] == [{"type": "text", "text": query["question"]}]
    body = dict(query, start="2026-01-01", end="2026-01-31", selected=proposal.json()["tools"])
    result = client.post(path, json=body).json()["results"]
    assert list(result) == ["date_range_comparison", "response_comparison"]
    assert "previous_review_h" in result["response_comparison"][0]
    assert client.post(path, json=dict(body, selected=["employee_load"])).status_code == 422
    stub.return_value = '{"tools":["employee_load"]}'
    assert client.post(path + "/suggest", json=query).status_code == 503
    with psycopg.connect(owner) as conn:
        assert conn.execute(
            "SELECT outcome FROM ai_executions WHERE operation='analytics' ORDER BY started_at"
        ).fetchall() == [("SUCCEEDED",), ("FAILED",)]
    admin = "/api/v1/staff/admin/ai"
    original = client.get(admin).json()["controls"]
    update = dict(previous=original, updated=dict(original, disabled=["analytics"]))
    assert client.put(admin, json=update).status_code == 204
    assert client.post(path + "/suggest", json=query).status_code == 503
    assert stub.await_count == 2


def test_catalog_and_scope(release: Release) -> None:
    from balagh.processing.jobs import Jobs

    client, db, _, _ = release
    admin = "/api/v1/staff/admin"
    reports_path = "/api/v1/staff/reports"
    keys = reports(release)
    asyncio.run(Jobs(db).sample(True))
    snapshot = client.get(admin + "/controls")
    assert snapshot.status_code == 200, snapshot.text
    assert snapshot.json()["worker"]["fresh"]
    category = snapshot.json()["categories"][0]
    roads = client.post(admin + "/departments", json={"name": "Roads"}).json()["id"]
    water = client.post(admin + "/departments", json={"name": "Water"}).json()["id"]
    category.update(departments=[roads], review_target_hours=10)
    assert client.put(admin + "/categories", json=category).status_code == 204
    category.pop("id")
    assert client.put(admin + "/categories", json=category).status_code == 409
    assert (
        client.patch(
            admin + "/departments/" + roads, json={"name": "Roads", "is_active": False}
        ).status_code
        == 409
    )
    assert (
        client.post(
            reports_path + "/" + keys[0] + "/notes", json={"body": "Internal only"}
        ).status_code
        == 204
    )
    assert client.get(reports_path + "/overview").json()["open"] == 3
    assert client.put(admin + "/analysis", json={"enabled": True}).status_code == 409
    for name, department in [("roadhead", roads), ("waterhead", water)]:
        response = client.post(
            admin + "/accounts",
            json={
                "username": name,
                "role": "HEAD",
                "department_id": department,
                "full_name": name,
                "password": "fixture password",
            },
        )
        assert response.status_code == 201
    sign_in(client, "waterhead")
    assert client.get(admin + "/controls").status_code == 403
    assert client.get(admin + "/operations").status_code == 403
    assert client.get(admin + "/ai").status_code == 403
    assert client.put(admin + "/ai", json={"previous": {}, "updated": {}}).status_code == 403
    assert client.get(admin + "/events").status_code == 403
    assert (
        client.post(
            admin + "/notifications/" + keys[0], json={"action": "retry", "attempts": 3}
        ).status_code
        == 403
    )
    assert client.get(reports_path).json() == []
    assert client.get(reports_path + "/export").json() == []
    assert client.get(reports_path + "/" + keys[0] + "/duplicates").status_code == 404
    assert (
        client.post(
            "/api/v1/staff/analytics",
            json={"start": "2026-01-01", "end": "2026-02-01", "department": roads},
        ).status_code
        == 403
    )
    sign_in(client, "roadhead")
    assert len(client.get(reports_path).json()) == 3
    export = reports_path + "/export?state=UNDER_REVIEW&view=open&order=old&offset=50"
    rows = client.get(export).json()
    assert [r["reference"] for r in rows] == ["BLG-1", "BLG-2", "BLG-3"]
    assert set(rows[0]) == {"reference", "category", "received_at", "priority", "status", "overdue"}
    assert client.get(export + "&q=BLG-2").json() == rows[1:2]
    assert client.get(reports_path + "/export?view=verification").json() == []
    detail = client.get(reports_path + "/" + keys[0])
    assert detail.status_code == 200 and detail.json()["notes"][0]["body"] == "Internal only"


def test_employee_guidance(release: Release, monkeypatch: pytest.MonkeyPatch) -> None:
    import json

    import httpx2 as http

    from balagh.knowledge.employee_import import fingerprint, publish
    from balagh.knowledge.search import StaffScope
    from balagh.knowledge.staff_search import search_one
    from balagh.processing.groq import ANSWER_MODEL, Groq

    client, db, tenant, owner = release
    admin = "/api/v1/staff/admin"
    path = "/api/v1/staff/library"
    dept = client.post(admin + "/departments", json={"name": "Water"}).json()["id"]
    other = client.post(admin + "/departments", json={"name": "Roads"}).json()["id"]
    for username, role, d in [("operator", "EMPLOYEE", other), ("supervisor", "HEAD", dept)]:
        assert (
            client.post(
                admin + "/accounts",
                json=dict(
                    role=role,
                    department_id=d,
                    full_name=username,
                    username=username,
                    password="fixture password",
                ),
            ).status_code
            == 201
        )
    restricted = client.post(
        path,
        json=dict(
            title="Restricted",
            markdown="معلومات المياه الخاصة",
            visibility="INTERNAL",
            department_id=dept,
        ),
    ).json()["id"]
    assert client.post(f"{path}/{restricted}/approve").status_code == 204
    assert asyncio.run(index_one(db, Model(), VERSION))
    with psycopg.connect(owner) as conn:
        conn.execute("UPDATE municipalities SET code='jenin-municipality' WHERE id=%s", (tenant,))
    pack = {"01_demo": "# دليل\n## السلامة\nتجنب الاقتراب من تسرب المياه"}
    data = Database(owner)
    for expected in [1, 0]:
        assert asyncio.run(publish(data, pack, fingerprint(pack), Model())) == expected
    assert not asyncio.run(retrieve(db, tenant, VERSION, VECTOR, "المياه"))
    assert (
        len(
            asyncio.run(
                retrieve(db, tenant, VERSION, VECTOR, "المياه", staff=StaffScope(False, UUID(dept)))
            )
        )
        == 2
    )
    sign_in(client, "operator")
    assert client.get(path).status_code == 403
    assert client.post(f"{path}/{restricted}/retire").status_code == 403

    abstain = False

    def answer(request: http.Request) -> http.Response:
        body = json.loads(request.content)
        assert body["model"] == ANSWER_MODEL
        sources = json.loads(body["messages"][1]["content"][0]["text"])["sources"]
        assert len(sources) == 1 and "الخاصة" not in sources[0]["text"]
        payload = dict(
            answer="١. تجنب الاقتراب\n٢. ابتعد عن التسرب",
            evidence=[1],
        )
        if abstain:
            payload = dict(answer="", evidence=[])
        return http.Response(
            200,
            json={
                "usage": {"total_tokens": 43},
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}],
            },
        )

    async def process() -> None:
        async with http.AsyncClient(transport=http.MockTransport(answer)) as c:
            assert await search_one(db, Model(), VERSION, Groq(c, "fixture"))

    def ask() -> str:
        return (
            path
            + "/search/"
            + str(client.post(path + "/search", json={"question": "المياه"}).json()["id"])
        )

    url = ask()
    asyncio.run(process())
    with psycopg.connect(owner) as conn:
        assert conn.execute(
            "SELECT tokens FROM ai_executions WHERE operation='employee' AND outcome='SUCCEEDED'"
        ).fetchone() == (43,)
    result = client.get(url).json()
    assert result["answer"] == "• تجنب الاقتراب\n• ابتعد عن التسرب"
    assert result["hits"][0]["section"] == "السلامة"
    assert client.get(admin + "/ai").status_code == 403

    abstain = True
    unanswered = ask()
    asyncio.run(process())
    excerpts = client.get(unanswered).json()
    assert excerpts["answer"] is None
    assert any(hit["guidance"] for hit in excerpts["hits"])
    abstain = False

    async def unavailable(request: http.Request) -> http.Response:
        return http.Response(403)

    async def denied() -> None:
        async with http.AsyncClient(transport=http.MockTransport(unavailable)) as c:
            assert await search_one(db, Model(), VERSION, Groq(c, "fixture"))

    url = ask()
    asyncio.run(denied())
    fallback = client.get(url).json()
    assert fallback["unavailable"] and fallback["hits"] and fallback["answer"] is None
    sign_in(client, "supervisor")
    assert client.get(url).status_code == 404
    url = ask()
    asyncio.run(process())
    with psycopg.connect(owner) as conn:
        conn.execute(
            "UPDATE knowledge_editions SET state='RETIRED' WHERE operator_guidance IS NOT NULL"
        )
    assert client.get(url).json() == {"state": "READY", "hits": [], "answer": None}

    # An account revoked during ranking must not consume a hosted call.
    from typing import Any

    from balagh.knowledge import staff_search

    async def revoke(*args: Any, **kwargs: Any) -> Any:
        rows = await retrieve(*args, **kwargs)
        assert any(row["operator_guidance"] for row in rows)
        with psycopg.connect(owner) as conn:
            conn.execute("UPDATE staff_accounts SET is_active=false WHERE username='supervisor'")
        return rows

    with psycopg.connect(owner) as conn:
        conn.execute(
            "UPDATE knowledge_editions SET state='ACTIVE' WHERE operator_guidance IS NOT NULL"
        )
        previous = conn.execute(
            "SELECT count(*) FROM ai_executions WHERE operation='employee'"
        ).fetchone()
    monkeypatch.setattr(staff_search, "retrieve", revoke)
    url = ask()
    asyncio.run(process())
    assert client.get(url).status_code == 401
    with psycopg.connect(owner) as conn:
        assert (
            conn.execute("SELECT count(*) FROM ai_executions WHERE operation='employee'").fetchone()
            == previous
        )


def test_question_categories_and_dates() -> None:
    from datetime import date

    from balagh.staff.questions import interpret

    roads, lights = uuid4(), uuid4()
    catalog = [(roads, "roads", "Roads"), (lights, "street-lighting", "Street Lighting")]
    today = date(2026, 12, 20)
    lighting = "كم عدد بلاغات إنارة الشوارع آخر ٧ أيام؟"
    plan = interpret(lighting, today, today, None, catalog, today)
    assert plan and plan.tool == "report_statistics" and plan.category == lights
    assert plan.start == date(2026, 12, 14) and plan.end == today
    assert interpret(lighting, today, today, roads, catalog, today) is None
    assert interpret("بلاغات إنارة الشوارع والطرق", today, today, None, catalog, today) is None


def test_questions(release: Release) -> None:
    from datetime import date, timedelta

    from psycopg.rows import DictRow

    client, _, _, owner = release
    reports(release)
    with psycopg.connect(owner) as conn:
        # Two reviewed reports, one still missing a review event, one repeat review.
        conn.execute("""
            INSERT INTO report_status_history
            (municipality_id, report_id, created_at, new_status, actor_type)
            SELECT municipality_id, id, received_at + minutes * interval '1 minute',
                   'UNDER_REVIEW', 'SYSTEM'
            FROM reports JOIN (VALUES ('BLG-1', 30), ('BLG-1', 90), ('BLG-2', 60))
              AS sample(ref,minutes) ON reports.reference=sample.ref
            """)

    def ask(question: str) -> DictRow:
        answer = client.post(
            "/api/v1/staff/analytics",
            json={
                "question": question,
                "start": str(date.today() - timedelta(days=2)),
                "end": str(date.today() + timedelta(days=1)),
            },
        )
        assert answer.status_code == 200, answer.text
        return dict(answer.json())

    for text, tool in [
        ("Which department has the most overdue reports?", "department_overdue"),
        ("ما متوسط وقت المراجعة؟", "timing"),
        ("How long did reports wait for review?", "timing"),
        ("Compare review times this month", "response_comparison"),
        ("قارن أوقات المراجعة الشهر الماضي", "response_comparison"),
        ("هل زادت بلاغات الطرق هذا الشهر؟", "date_range_comparison"),
        ("Which issue category increased this month?", "category_growth"),
        ("أين تتركز بلاغات الطرق؟", "geographic_aggregation"),
        ("How many road reports did we receive?", "report_statistics"),
    ]:
        assert list(ask(text)["results"]) == [tool]
    timing = ask("كم استغرقنا لبدء مراجعة البلاغات؟")["results"]["timing"][0]
    assert timing["reviewed"] == 2 and timing["review_mean_h"] == 0.8
    assert timing["resolved"] == 0 and timing["resolution_mean_h"] is None
    for text in [
        "compare resolution times",
        "reports for Sam",
        "reports or ratings and timing",
        "كم عدد بلاغات المياه؟",
        "show reports today last month",
        "select * from reports",
    ]:
        assert ask(text)["refused"]


def test_policy_context(release: Release) -> None:
    from balagh.analysis.service import Analysis
    from balagh.processing.jobs import Jobs

    client, db, tenant, owner = release
    keys = reports(release)
    path = "/api/v1/staff/library"
    dept = client.post("/api/v1/staff/admin/departments", json={"name": "Water"}).json()["id"]
    public = ""
    for scope in ("PUBLIC", "INTERNAL"):
        result = client.post(
            path,
            json={
                "title": "Water " + scope,
                "markdown": "# صفحة / Page 1\nالمياه وإصلاح التسرب حسب الأولوية",
                "visibility": scope,
                "department_id": dept if scope == "INTERNAL" else None,
            },
        )
        doc = result.json()["id"]
        if scope == "PUBLIC":
            public = doc
        assert client.post(f"{path}/{doc}/approve").status_code == 204
        assert asyncio.run(index_one(db, Model(), VERSION))
    with psycopg.connect(owner) as conn:
        conn.execute(
            """INSERT INTO app_config(municipality_id,key,value,category)
            VALUES (%s,'report_analysis_enabled','true','ai')""",
            (tenant,),
        )
        conn.execute("UPDATE reports SET current_department_id=%s WHERE id=%s", (dept, keys[0]))
    worker = Analysis(Jobs(db), encoder=Model)
    assert asyncio.run(worker.reconcile()) == 3
    for _ in keys:
        assert asyncio.run(worker.process_one())

    def evidence(key: str) -> list[str]:
        res = client.get(f"/api/v1/staff/reports/{key}/analysis")
        assert res.status_code == 200, res.text
        analysis = res.json()["analyses"][0]
        assert analysis["status"] == "COMPLETE"
        return sorted(item["visibility"] for item in analysis["sources"])

    assert evidence(keys[0]) == ["INTERNAL", "PUBLIC"]
    assert evidence(keys[1]) == ["PUBLIC"]
    metrics = client.post(
        "/api/v1/staff/analytics", json={"start": "2001-01-01", "end": "2001-01-01", "period": None}
    )
    assert metrics.json()["results"]["agents"] == []
    from datetime import date, timedelta

    metrics = client.post(
        "/api/v1/staff/analytics",
        json={
            "start": str(date.today() - timedelta(days=2)),
            "end": str(date.today() + timedelta(days=1)),
        },
    )
    runs = metrics.json()["results"]["agents"]
    assert len(runs) == 3 and all(r["succeeded"] == 3 and not r["failed"] for r in runs)
    with psycopg.connect(owner) as conn:
        conn.execute("UPDATE reports SET current_department_id=NULL WHERE id=%s", (keys[0],))
    assert client.post(f"{path}/{public}/retire").status_code == 204
    assert not evidence(keys[0])
    stats = client.get("/api/v1/staff/admin/operations").json()
    assert {a["operation"] for a in stats["agents"]} == {"triage", "priority", "location"}
    assert all(a["runs"] == 3 for a in stats["agents"])
    assert "التسرب" not in str(stats)


def test_evidence_outage_is_advisory(release: Release) -> None:
    from balagh.analysis.service import Analysis
    from balagh.processing.jobs import Jobs

    client, db, tenant, owner = release
    keys = reports(release)
    with psycopg.connect(owner) as conn:
        conn.execute(
            """INSERT INTO app_config(municipality_id,key,value,category)
        VALUES (%s,'report_analysis_enabled','true','ai')""",
            (tenant,),
        )
        conn.execute("UPDATE reports SET received_at=now() WHERE id=%s", (keys[0],))

    def unavailable() -> Model:
        raise RuntimeError("unavailable")

    worker = Analysis(Jobs(db), encoder=unavailable)
    assert asyncio.run(worker.reconcile()) == 3
    assert asyncio.run(worker.process_one())
    with psycopg.connect(owner) as conn:
        row = conn.execute("SELECT report_id FROM ai_jobs WHERE status='SUCCEEDED'").fetchone()
        assert row
    result = client.get(f"/api/v1/staff/reports/{row[0]}/analysis").json()["analyses"][0]
    assert result["status"] == "COMPLETE" and result["policy_state"] == "UNAVAILABLE"
    assert result["sources"] == []
    detail = client.get(f"/api/v1/staff/reports/{row[0]}").json()
    assert detail["status"] == "UNDER_REVIEW" and detail["priority"] is None


def test_operations(release: Release) -> None:
    client, db, tenant, owner = release
    reports(release)
    admin = "/api/v1/staff/admin"
    with psycopg.connect(owner) as conn:
        jobs = conn.execute(
            """INSERT INTO notification_jobs(municipality_id,recipient_citizen_id,
          notification_type,idempotency_key,report_id,status,attempt_count,last_error,payload)
          SELECT municipality_id,citizen_id,'SUBMITTED',reference,id,'DEAD',3,'rate_limited',
          '{"private":"fixture"}' FROM reports WHERE municipality_id=%s RETURNING id""",
            (tenant,),
        ).fetchall()
    data = client.get(admin + "/operations")
    assert data.status_code == 200, data.text
    assert data.json()["dead"][0]["error"] == "rate_limited"
    assert len(data.json()["dead"]) == 3 and "private" not in data.text
    for i, action in enumerate(["retry", "archive"]):
        path = admin + "/notifications/" + str(jobs[i][0])
        body = {"action": action, "attempts": 3}
        assert client.post(path, json=dict(body, attempts=1)).status_code == 409
        assert client.post(path, json=body).status_code == 204
        assert client.post(path, json=body).status_code == 409
    assert len(client.get(admin + "/operations").json()["dead"]) == 1
    events = client.get(admin + "/events?action=notification").json()
    assert {e["action"] for e in events} == {"NOTIFICATION_REQUEUED", "NOTIFICATION_ARCHIVED"}
    assert "metadata" not in events[0]
    from balagh.processing.jobs import Jobs, Queue

    claim = asyncio.run(Jobs(db).claim(Queue.NOTIFICATION))
    assert claim and claim.job_id == jobs[0][0] and claim.attempt == 4
    with psycopg.connect(owner) as conn:
        assert conn.execute(
            "SELECT max_attempts FROM notification_jobs WHERE id=%s", (jobs[0][0],)
        ).fetchone() == (6,)
        assert conn.execute(
            "SELECT count(*) FROM audit_logs WHERE metadata->>'revision'='0019'"
            " AND metadata->>'direction'='upgrade'"
        ).fetchone() == (1,)
        conn.execute("SET LOCAL ROLE balagh_api")
        assert (
            conn.execute(
                "UPDATE notification_jobs SET status='ARCHIVED' WHERE status='PENDING'"
            ).rowcount
            == 0
        )
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SELECT payload FROM notification_jobs")


def test_municipal_controls_and_shared_budget(release: Release) -> None:
    from uuid import uuid4

    from balagh.processing.adapters import AdapterError
    from balagh.processing.groq import ANSWER_MODEL, ASR_MODEL
    from balagh.processing.jobs import Jobs
    from balagh.processing.usage import execution, tokens

    client, worker, tenant, owner = release
    web = Database(make_conninfo(owner, user="api_login"))
    path = "/api/v1/staff/admin/ai"
    with psycopg.connect(owner) as conn:
        conn.execute(
            """WITH citizen AS (
                INSERT INTO citizen_accounts(municipality_id,telegram_user_id)
                VALUES (%s, 99) RETURNING id,municipality_id)
            INSERT INTO knowledge_questions
            (municipality_id,citizen_id,update_id,question,finished_at,outcome,cited_document_ids)
            SELECT municipality_id,id,n,'',now(),outcome,ARRAY[gen_random_uuid()]
            FROM citizen CROSS JOIN unnest(ARRAY['ANSWERED','ABSTAINED','DELIVERY_FAILED'])
            WITH ORDINALITY AS result(outcome,n)""",
            (tenant,),
        )
    jobs = Jobs(worker)
    jobs.capabilities = {"citizen": True, "employee": False}
    asyncio.run(jobs.sample(True))
    current = client.get(path).json()
    assert current["worker"]["fresh"] and current["worker"]["capabilities"] == jobs.capabilities
    assert current["worker"]["questions_7d"] == {
        "cited": 1,
        "abstained": 1,
        "generation_failed": 0,
        "delivery_failed": 1,
    }
    update = {
        "previous": current["controls"],
        "updated": {"monthly_requests": 1, "disabled": ["vision"]},
    }
    assert client.put(path, json=update).status_code == 204
    assert client.put(path, json=update).status_code == 409
    assert client.put(path, json=dict(update, updated={"monthly_requests": -1})).status_code == 422

    async def request(speech: bool) -> str:
        try:
            async with execution(
                web if speech else worker,
                tenant,
                uuid4(),
                "speech" if speech else "citizen",
                ASR_MODEL if speech else ANSWER_MODEL,
            ):
                tokens.set(72)
                await asyncio.sleep(0.02)
                return "allowed"
        except AdapterError as exc:
            return exc.code

    async def check() -> None:
        assert sorted(await asyncio.gather(request(True), request(False))) == [
            "allowed",
            "monthly_limit",
        ]
        with pytest.raises(AdapterError, match="municipal_pause"):
            async with execution(worker, tenant, uuid4(), "vision", "vision-model"):
                pytest.fail("paused provider was reached")
        with pytest.raises(ValueError):
            async with execution(worker, tenant, uuid4(), "index"):
                raise ValueError("synthetic private document")

    asyncio.run(check())
    data = client.get(path).json()
    assert data["used"] == 1 and "private document" not in str(data)
    assert sum(r["tokens"] or 0 for r in data["usage"]) == 72
    assert {r["state"] for r in data["usage"]} == {"SUCCEEDED", "BLOCKED", "FAILED"}
    with psycopg.connect(owner) as conn:
        assert conn.execute(
            "SELECT count(*) FROM audit_logs WHERE action='AI_CONTROLS_CHANGED'"
        ).fetchone() == (1,)
        conn.execute("SET LOCAL ROLE balagh_api")
        assert conn.execute("UPDATE ai_executions SET outcome='FAILED'").rowcount == 0


def test_management_and_public_outcome(release: Release) -> None:
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    client, _, _, owner = release
    key = reports(release)[0]
    today = datetime.now(ZoneInfo("Asia/Hebron")).date()
    path = "/api/v1/staff/analytics"
    for period in ["week", "month"]:
        response = client.post(
            path,
            json=dict(start="2000-01-01", end="2000-01-02", question="All names", period=period),
        )
        assert response.status_code == 200, response.text
        data = response.json()
        end = (today if period == "week" else today.replace(day=1)) - timedelta(days=1)
        start = end - timedelta(days=6) if period == "week" else end.replace(day=1)
        assert data["filters"]["start"] == str(start) and data["filters"]["end"] == str(end)
        assert "employee_load" not in data["results"] and not data["filters"]["question"]
    path = f"/api/v1/staff/reports/{key}"
    for action, expected in [("reject", "public explanation"), ("reopen_rejected", None)]:
        version = client.get(path + "/workflow").json()["version"]
        response = client.post(
            path + "/transitions",
            json=dict(action=action, version=version, reason=expected or "internal only"),
        )
        assert response.status_code == 200, response.text
        with psycopg.connect(owner) as conn:
            assert conn.execute(
                "SELECT public_resolution FROM reports WHERE id=%s", (key,)
            ).fetchone() == (expected,)


def test_vision_pause_and_quota_recovery(release: Release) -> None:
    from balagh.analysis.service import Analysis
    from balagh.processing.adapters import AdapterError
    from balagh.processing.jobs import Jobs, Queue

    client, db, tenant, owner = release
    report = reports(release)[0]
    with psycopg.connect(owner) as conn:
        conn.execute(
            """INSERT INTO app_config(municipality_id,key,value,category)
            VALUES (%s,'report_analysis_enabled','true','ai')""",
            (tenant,),
        )
        conn.execute(
            """WITH media AS (
          INSERT INTO report_attachments(municipality_id,report_id,storage_path,media_type,
             mime_type,file_size,display_order)
          VALUES (%s,%s,'private/fixture','IMAGE','image/jpeg',12,1)
          RETURNING id, municipality_id,report_id)
          INSERT INTO ai_jobs(municipality_id,report_id,attachment_id,idempotency_key)
          SELECT municipality_id,report_id,id,'fixture-image' FROM media""",
            (tenant, report),
        )
    jobs = Jobs(db)
    analysis = Analysis(jobs)
    assert asyncio.run(analysis.reconcile()) == 2  # Wait for the third report's image.
    path = "/api/v1/staff/admin/ai"
    original = client.get(path).json()["controls"]
    paused = dict(original, disabled=["vision"])
    assert client.put(path, json=dict(previous=original, updated=paused)).status_code == 204
    assert not asyncio.run(jobs.claim(Queue.IMAGE))
    assert asyncio.run(analysis.reconcile()) == 1
    assert asyncio.run(analysis.reconcile()) == 0
    with psycopg.connect(owner) as conn:
        assert conn.execute(
            "SELECT count(*) FROM ai_analyses WHERE report_id=%s", (report,)
        ).fetchone() == (1,)
    assert client.put(path, json=dict(previous=paused, updated=original)).status_code == 204
    claim = asyncio.run(jobs.claim(Queue.IMAGE))
    assert claim and claim.attempt == 1
    assert asyncio.run(jobs.finish(claim, error=AdapterError("monthly_limit", transient=False)))
    with psycopg.connect(owner) as conn:
        assert conn.execute(
            """SELECT status,attempt_count,lease_owner,run_after>now()
            FROM ai_jobs WHERE id=%s""",
            (claim.job_id,),
        ).fetchone() == ("RETRY_PENDING", 0, None, True)
