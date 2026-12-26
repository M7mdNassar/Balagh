import asyncio
import json
import logging
from pathlib import Path
from unittest.mock import AsyncMock, Mock
from uuid import UUID, uuid4

import httpx2 as http
import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo
from psycopg.types.json import Jsonb
from test_database_baseline import migrate, new_id, run_migration
from test_durable_processing import LocalAdapters, seed

from balagh.citizen import issue_token
from balagh.knowledge.publication import REGISTRY_KEY, Citation
from balagh.knowledge.search import retrieve, sources_active
from balagh.knowledge.service import Knowledge, enqueue, unavailable
from balagh.main import app
from balagh.processing.database import Database
from balagh.processing.groq import ANSWER_MODEL, Groq
from balagh.processing.jobs import Consumer, Jobs, Queue
from balagh.staff.auth import PASSWORDS

ORIGIN = {"Origin": "https://testserver"}


def test_citizen_tracking_with_restricted_api(
    postgres: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run_migration(postgres, "upgrade", "head")
    tenant = seed(postgres)
    owner = make_conninfo(**postgres)
    api = make_conninfo(owner, user="api_login")
    with psycopg.connect(owner) as conn:
        conn.execute("CREATE ROLE api_login LOGIN IN ROLE balagh_api")
        citizen = new_id(
            conn,
            """INSERT INTO citizen_accounts (municipality_id,telegram_user_id)
                         VALUES (%s,41) RETURNING id""",
            (tenant,),
        )
        other = new_id(
            conn,
            """INSERT INTO citizen_accounts (municipality_id,telegram_user_id)
                         VALUES (%s,42) RETURNING id""",
            (tenant,),
        )
        conn.execute(
            """INSERT INTO staff_accounts
            (municipality_id,username,password_hash,full_name,role)
            VALUES (%s,'admin',%s,'Fixture','ADMIN')""",
            (tenant, PASSWORDS.hash("fixture password")),
        )

        def report(person: UUID, reference: str) -> UUID:
            return new_id(
                conn,
                """INSERT INTO reports (municipality_id,citizen_id,category_id,
                       reference,description,input_method,status,latitude,longitude,location_confidence,client_nonce)
                       SELECT %s,%s,id,%s,'Private data','TEXT','RESOLVED',32,35,'EXACT',
                              gen_random_uuid()
                       FROM issue_categories WHERE municipality_id=%s LIMIT 1 RETURNING id""",
                (tenant, person, reference, tenant),
            )

        own_report = report(citizen, "BLG-FIXTURE-41")
        other_report = report(other, "BLG-FIXTURE-42")
        conn.execute(
            """UPDATE reports SET public_resolution='ملخص عام', status='CLOSED',
                     closure_type='VERIFIED',closed_at=now() WHERE id=%s""",
            (own_report,),
        )

    async def mint() -> str:
        async with Database(api).transaction() as conn:
            return await issue_token(conn, tenant, citizen, 180)

    token = asyncio.run(mint())
    for name, value in {
        "PROCESSING_DATABASE_URL": api,
        "STAFF_REVIEW_ENABLED": "true",
        "CITIZEN_LIFECYCLE_ENABLED": "true",
        "REPORT_WORKFLOW_ENABLED": "true",
        "ALLOWED_ORIGINS": "https://testserver",
        "SESSION_SECRET": "x" * 32,
    }.items():
        monkeypatch.setenv(name, value)
    with TestClient(app, base_url="https://testserver") as client:
        path = f"/api/v1/citizen/reports/{own_report}"
        assert client.get(path).status_code == 401
        exchange = "/api/v1/citizen/exchange"
        assert client.post(exchange, json={"token": token}).status_code == 403
        assert client.post(exchange, json={"token": token}, headers=ORIGIN).status_code == 204
        assert client.post(exchange, json={"token": token}, headers=ORIGIN).status_code == 409
        assert client.get(path).status_code == 401
        assert (
            client.post(exchange, json={"token": asyncio.run(mint())}, headers=ORIGIN).status_code
            == 204
        )
        assert client.get("/api/v1/citizen/reports?offset=1&limit=1").json() == []
        assert client.get(f"/api/v1/citizen/reports/{other_report}").status_code == 404
        detail = client.get(path)
        assert detail.headers["Cache-Control"] == "no-store"
        assert detail.json()["resolution"] == "ملخص عام"
        assert (detail.json()["latitude"], detail.json()["longitude"]) == (32, 35)
        assert "latitude" not in client.get("/api/v1/citizen/reports").json()[0]
        assert "Private data" not in detail.text
        assert (
            client.post(path + "/feedback", json={"rating": 5}, headers=ORIGIN).status_code == 204
        )
        assert (
            client.post(path + "/feedback", json={"rating": 5}, headers=ORIGIN).status_code == 409
        )
        assert (
            client.post(
                path + "/reopen", json={"reason": "المشكلة مستمرة"}, headers=ORIGIN
            ).status_code
            == 204
        )
        assert (
            client.post(
                path + "/reopen", json={"reason": "المشكلة مستمرة"}, headers=ORIGIN
            ).status_code
            == 409
        )

        login = client.post(
            "/api/v1/auth/staff/login",
            json={
                "username": "admin",
                "password": "fixture password",
            },
            headers=ORIGIN,
        )
        assert login.status_code == 200
        staff_headers = {**ORIGIN, "X-CSRF-Token": login.json()["csrf_token"]}
        admin = "/api/v1/staff/admin"
        department = client.post(
            admin + "/departments", json={"name": "Road Maintenance"}, headers=staff_headers
        )
        assert department.status_code == 201
        employee = client.post(
            admin + "/accounts",
            json={
                "username": "employee",
                "full_name": "Employee",
                "role": "EMPLOYEE",
                "department_id": department.json()["id"],
                "password": "fixture password",
            },
            headers=staff_headers,
        )
        assert employee.status_code == 201
        assert "password" not in client.get(admin).text
        workflow = client.get(f"/api/v1/staff/reports/{own_report}/workflow").json()
        assert workflow["pending_reopen"]["reason"] == "المشكلة مستمرة"
        decision = client.post(
            f"/api/v1/staff/reports/{own_report}/reopen/{workflow['pending_reopen']['id']}",
            json={"version": workflow["version"], "approve": False, "reason": "Internal reason"},
            headers=staff_headers,
        )
        assert decision.status_code == 200
        assert client.get(path).json()["reopen_status"] == "DECLINED"
        with psycopg.connect(owner) as conn:
            conn.execute(
                """INSERT INTO report_status_history
                (municipality_id,report_id,actor_type,new_status,created_at,citizen_visible)
                SELECT %s,%s,'SYSTEM',CASE WHEN n=0 THEN 'CLOSED' ELSE 'UNDER_REVIEW' END,
                    now()-n*interval '1 second',n<>1 FROM generate_series(0,101) n""",
                (tenant, own_report),
            )
        pages = [client.get(path, params={"history_offset": n}).json() for n in (0, 50, 100)]
        assert [len(p["history"]) for p in pages] == [50, 50, 1]
        assert [p["older_history"] for p in pages] == [True, True, False]
        assert pages[0]["history"][-1]["new_status"] == "CLOSED"
        assert len({h["created_at"] for p in pages for h in p["history"]}) == 101
        assert "Internal reason" not in client.get(path).text
        assert (
            client.post(path + "/reopen", json={"reason": "Repeat"}, headers=ORIGIN).status_code
            == 409
        )
        assert client.post("/api/v1/citizen/logout", headers=ORIGIN).status_code == 204
        assert client.get(path).status_code == 401


@pytest.mark.parametrize("mini", [False, True])
def test_public_knowledge_scope_and_recovery(
    postgres: dict[str, str], monkeypatch: pytest.MonkeyPatch, mini: bool
) -> None:
    logged = Mock()
    monkeypatch.setattr(logging.getLogger("balagh.knowledge.service"), "info", logged)
    run_migration(postgres, "upgrade", "head")
    run_migration(postgres, "downgrade", "0006")
    run_migration(postgres, "upgrade", "head")
    tenant = seed(postgres)
    owner = make_conninfo(**postgres)
    vector = "[" + ",".join(["1", *(["0"] * 383)]) + "]"
    with psycopg.connect(owner) as conn:
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone() == ("0023",)
        conn.execute("SET LOCAL search_path=pg_catalog,public,extensions")
        conn.execute("CREATE ROLE worker_login LOGIN IN ROLE balagh_worker")
        conn.execute("CREATE ROLE api_login LOGIN IN ROLE balagh_api")
        citizen = new_id(
            conn,
            """INSERT INTO citizen_accounts(municipality_id,telegram_user_id)
                         VALUES (%s,55) RETURNING id""",
            (tenant,),
        )
        other = new_id(
            conn, "INSERT INTO municipalities(name,code) VALUES ('Other','other') RETURNING id", ()
        )
        publications = {}
        flags: list[dict[str, object] | None] = [
            {},
            {},
            {},
            {"valid_until": "2000-01-01"},
            {"valid_from": "2999-01-01"},
            {"audience": "STAFF"},
            {"approval": "PENDING"},
            None,
        ]
        for index, rule in enumerate(flags):
            municipality = other if index == 2 else tenant
            active = index != 1
            identifier = new_id(
                conn,
                """INSERT INTO knowledge_documents
                       (municipality_id,source_key,title,content_hash,embedding_version,active)
                       VALUES (%s,%s,%s,%s,'fixture',%s) RETURNING id""",
                (municipality, f"doc-{index}", f"Source {index}", "a" * 64, active),
            )
            conn.execute(
                """INSERT INTO knowledge_chunks
                       (municipality_id,document_id,ordinal,content,embedding)
                       VALUES (%s,%s,0,'مَواعيد البَلديّة',%s::vector)""",
                (municipality, identifier, vector),
            )
            if rule is not None:
                citation = Citation(
                    source_id=f"doc-{index}", title=f"Source {index}", verification="OFFICIAL"
                ).model_dump(mode="json")
                publications[str(identifier)] = [{**citation, **rule}]
        conn.execute(
            """INSERT INTO app_config (municipality_id,key,value,category)
               VALUES (%s,%s,%s,'KNOWLEDGE')""",
            (tenant, REGISTRY_KEY, Jsonb({"documents": publications})),
        )

    worker_db = Database(make_conninfo(owner, user="worker_login"))
    web_db = Database(make_conninfo(owner, user="api_login"))

    class Encoder:
        def encode(self, text: str, *, query: bool) -> str:
            assert query and text == "ما هي مواعيد البلدية؟"
            return vector

    inference_calls = 0

    def completion(request: http.Request) -> http.Response:
        nonlocal inference_calls
        inference_calls += 1
        body = json.loads(request.content)
        assert body["model"] == ANSWER_MODEL
        assert "Source 1" not in request.content.decode()
        return http.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": json.dumps(
                                {
                                    "answer": "راجع مواعيد البلدية المنشورة.",
                                    "evidence": [1],
                                }
                            )
                        },
                    }
                ]
            },
        )

    async def process() -> None:
        rows = await retrieve(worker_db, tenant, "fixture", vector, "مواعيد البلدية")
        assert len(rows) == 1 and rows[0]["title"] == "Source 0"
        assert rows[0]["lexical_score"] > 0
        assert await sources_active(worker_db, tenant, [rows[0]["document_id"]])
        assert await retrieve(worker_db, tenant, "wrong", vector, "مواعيد البلدية") == []
        async with web_db.transaction() as conn:
            if mini:
                await conn.execute(
                    """INSERT INTO knowledge_questions
                (municipality_id,citizen_id,mini_key,question) VALUES (%s,%s,%s,%s)""",
                    (tenant, citizen, uuid4(), "ما هي مواعيد البلدية؟"),
                )
            else:
                assert await enqueue(conn, tenant, citizen, 123, "ما هي مواعيد البلدية؟")
            assert not await enqueue(conn, tenant, citizen, 124, "ما هي مواعيد البلدية؟")
        # Simulate an earlier worker losing its lease. No question data is erased before retry.
        async with Database(owner).transaction() as conn:
            await conn.execute("""UPDATE knowledge_questions SET lease_owner=gen_random_uuid(),
                               attempts=1,lease_until=now()-interval '1 second'""")
        telegram = LocalAdapters()
        async with (
            worker_db.pooled(max_size=2),
            http.AsyncClient(transport=http.MockTransport(completion)) as client,
        ):
            knowledge = Knowledge(
                worker_db,
                telegram,
                Groq(client, "fixture-key"),
                Path("."),
                prompt="Jenin fixture",
            )
            telegram.send_failure = True
            claims = await asyncio.gather(
                knowledge.process_one(Encoder(), "fixture"),
                knowledge.process_one(Encoder(), "fixture"),
            )
            assert sorted(claims) == [False, True]
            async with Database(owner).transaction() as conn:
                await conn.execute("UPDATE knowledge_questions SET due_at=now()")
            telegram.send_failure = False
            assert await knowledge.process_one(Encoder(), "fixture")
            assert not await knowledge.process_one(Encoder(), "fixture")
        if mini:
            async with web_db.transaction() as conn:
                saved = await (
                    await conn.execute(
                        """SELECT mini_answer,cited_document_ids
                    FROM knowledge_questions WHERE citizen_id=%s""",
                        (citizen,),
                    )
                ).fetchone()
                assert saved and "Source 0" in saved["mini_answer"]
            assert await sources_active(web_db, tenant, saved["cited_document_ids"])
            async with Database(owner).transaction() as conn:
                await conn.execute("""UPDATE knowledge_questions
                SET finished_at=now()-interval '11 minutes'""")
            async with web_db.transaction() as conn:
                expired = await (
                    await conn.execute("SELECT mini_answer FROM knowledge_questions")
                ).fetchone()
                assert not expired
        assert inference_calls == 1
        assert len(telegram.deliveries) == 1 and "Source 0" in telegram.deliveries[0][1]

    asyncio.run(process())
    generated, delivered = [call.kwargs["extra"]["fields"] for call in logged.call_args_list]
    assert generated["question_id"] == delivered["question_id"]
    assert generated["outcome"] == "RETRY" and generated["db_transactions"] == 8
    assert delivered["outcome"] == "ANSWERED" and delivered["cached_answer"]
    assert delivered["db_transactions"] == 3 and "groq_ms" not in delivered
    for key in (
        "due_wait_ms",
        "claim_ms",
        "embedding_ms",
        "retrieval_ms",
        "groq_ms",
        "citation_ms",
        "telegram_ms",
        "db_acquire_ms",
        "duration_ms",
    ):
        assert generated[key] >= 0
    assert all(term not in str(generated) for term in ("fixture", "البلدية", "Source 0"))
    with psycopg.connect(owner) as conn:
        assert conn.execute("SELECT outcome FROM knowledge_questions").fetchone() == ("ANSWERED",)
        assert conn.execute("SELECT attempts,question FROM knowledge_questions").fetchone() == (
            3,
            "",
        )
    with psycopg.connect(make_conninfo(owner, user="api_login")) as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SELECT title FROM knowledge_documents")


@pytest.mark.parametrize(
    ("question", "section", "guidance"),
    [
        ("كيف أشتكي؟", "الشكاوى", "اذكر موقع المشكلة ووصفها."),
        ("كيف بَشتكي؟", "تقديم شكوى", "اذكر موقع المشكلة ووصفها."),
        ("شو أعمل إذا المي مقطوعة؟", "انقطاع المياه", "حدد وقت البداية والحي والشارع."),
        ("انقطعت الميّة", "انقطاع المياه", "حدد وقت البداية والحي والشارع."),
    ],
)
def test_citizen_dialect_requires_relevant_literal_evidence(
    question: str, section: str, guidance: str
) -> None:
    from balagh.knowledge.service import citizen_search_text, select_answer, source_passages, topics

    content: str = f"دليل › {section}\n{guidance}\n\nدليل › الطرق\nحدد مكان الحفرة."
    row = {
        "content": content,
        "document_id": uuid4(),
        "ordinal": 0,
        "title": "دليل",
        "document_title": "دليل",
        "verification": "GENERAL_GUIDANCE",
    }
    terms = topics(citizen_search_text(question))
    spans = source_passages([row])
    assert terms & topics(content)
    for selected in (1, 2):
        answer = select_answer(json.dumps({"answer": guidance, "evidence": [selected]}), spans)
        text, ids = Knowledge._cited_answer(answer, [row], terms)
        if selected == 1:
            assert ids == [row["document_id"]] and section in text and guidance in text
        else:
            assert (text, ids) == (unavailable(), [])
    unrelated = topics(citizen_search_text("ما شروط منحة لدراسة الفيزياء في كندا؟"))
    assert unrelated and not unrelated & topics(content)


def test_citations_use_full_quote_to_distinguish_sections() -> None:
    from uuid import uuid4

    from balagh.knowledge.service import Answer, Evidence
    from balagh.knowledge.staff_search import reference

    content = "دليل › الطرق\nعند الإبلاغ عن حفرة\n\nدليل › المياه\nعند الإبلاغ عن\nتسرب مياه"
    quote = "عند الإبلاغ عن تسرب مياه"
    row = dict(
        content=content,
        document_id=uuid4(),
        ordinal=0,
        title="دليل",
        document_title="دليل",
        verification="GENERAL_GUIDANCE",
        content_hash="abcdef123456",
    )
    from balagh.knowledge.service import topics

    assert topics("مِيَاه") == topics("مياه")
    assert Knowledge._cited_answer(
        Answer(answer="تسرب مياه", evidence=[Evidence(source=1, quote=quote)]),
        [row],
        topics("الطرق"),
    ) == (unavailable(), [])
    assert reference(row, quote)["section"] == "المياه"
    text, ids = Knowledge._cited_answer(
        Answer(answer="تسرب مياه", evidence=[Evidence(source=1, quote=quote)]), [row], set()
    )
    assert ids == [row["document_id"]]
    assert "المياه" in text and "الطرق" not in text and "abcdef12" not in text
    for body in ("1. عند الإبلاغ\n2. تسرب مياه", "١) عند الإبلاغ\n٢) تسرب مياه"):
        rendered, sources = Knowledge._cited_answer(
            Answer(answer=body, evidence=[Evidence(source=1, quote=quote)]), [row], set()
        )
        assert sources and rendered.startswith("• عند الإبلاغ\n• تسرب مياه")
    for body in ("1. تسرب مياه\n2. خلال ٤٨ ساعة", "١.٥ دينار", "1. عند الإبلاغ\n3. تسرب"):
        assert Knowledge._cited_answer(
            Answer(answer=body, evidence=[Evidence(source=1, quote=quote)]), [row], set()
        ) == (unavailable(), [])
    assert Knowledge._cited_answer(
        Answer(answer="تسرب مياه", evidence=[Evidence(source=1, quote=quote + " غير وارد")]),
        [row],
        set(),
    ) == (unavailable(), [])


def test_overlap_preserves_distinct_citation_sources() -> None:
    from balagh.knowledge.service import source_passages

    text = "راجع طلبك باستخدام الرقم المرجعي"
    spans = source_passages(
        [
            {"document_id": "a", "content": text},
            {"document_id": "a", "content": text},
            {"document_id": "b", "content": text},
            {"document_id": "b", "content": text, "source_id": "other"},
        ]
    )
    assert [s.source for s in spans] == [1, 3, 4]


def test_selection_is_bound_to_the_offered_passages() -> None:
    from balagh.knowledge.service import select_answer, source_passages

    content = "دليل › الطرق\nعند الإبلاغ عن حفرة\n\nدليل › المياه\nعند الإبلاغ عن تسرب مياه"
    spans = source_passages([{"content": content}])
    selected = select_answer('{"answer":"تسرب مياه","evidence":[2,2]}', spans)
    assert len(selected.evidence) == 1
    assert selected.evidence[0].quote == "دليل › المياه عند الإبلاغ عن تسرب مياه"
    for invalid in ("0", "-1", "3", "1,3"):
        refused = select_answer('{"answer":"غير مدعوم","evidence":[' + invalid + "]}", spans)
        assert not refused.answer and not refused.evidence


def test_reference_requires_source_and_validates_link() -> None:
    from psycopg.rows import DictRow

    from balagh.knowledge.service import public_reference

    row: DictRow = dict(
        title="Guide v2",
        document_title="Guide",
        number=2,
        section="صفحة / Page 3",
        content_hash="a" * 64,
        source_url="https://example.org/guide",
    )
    reference = public_reference(row)
    assert reference and "Page 3" in reference and "v2" in reference and "https://" in reference
    assert "http:" not in (public_reference(dict(row, source_url="http://example.org")) or "")
    assert not public_reference(dict(row, title=None))


def test_cached_answer_rechecks_sources_and_reclaims_final_lease(postgres: dict[str, str]) -> None:
    run_migration(postgres, "upgrade", "head")
    tenant = seed(postgres)
    owner = make_conninfo(**postgres)
    with psycopg.connect(owner) as conn:
        conn.execute("CREATE ROLE worker_login LOGIN IN ROLE balagh_worker")
        for sender in (51, 52, 53):
            citizen = new_id(
                conn,
                """INSERT INTO citizen_accounts(municipality_id,telegram_user_id)
                VALUES (%s,%s) RETURNING id""",
                (tenant, sender),
            )
            conn.execute(
                """INSERT INTO knowledge_questions
                (municipality_id,citizen_id,update_id,question,answer,cited_document_ids)
                VALUES (%s,%s,%s,'test','withdrawn content',%s)""",
                (tenant, citizen, sender, [] if sender == 53 else [uuid4()]),
            )
        conn.execute("""UPDATE knowledge_questions SET lease_owner=gen_random_uuid(),
            lease_until=now()-interval '1 second',attempts=3 WHERE update_id=52""")

    async def check() -> None:
        db = Database(make_conninfo(owner, user="worker_login"))
        telegram = LocalAdapters()
        async with db.pooled(max_size=1):
            knowledge = Knowledge(db, telegram, Mock(), Path("."))
            assert await knowledge.process_one(Mock(), "fixture")
            assert await knowledge.process_one(Mock(), "fixture")
            assert sorted(telegram.deliveries) == [(51, unavailable()), (53, unavailable())]
            assert not await knowledge.process_one(Mock(), "fixture")

    asyncio.run(check())
    with psycopg.connect(owner) as conn:
        assert conn.execute("""SELECT outcome FROM knowledge_questions
            WHERE answer IS NULL AND lease_owner IS NULL ORDER BY update_id""").fetchall() == [
            ("ABSTAINED",),
            ("INTERRUPTED",),
            ("ABSTAINED",),
        ]
        assert conn.execute("""SELECT notification_type, report_id, payload
            FROM notification_jobs WHERE notification_type='QUESTION_FAILED'""").fetchall() == [
            ("QUESTION_FAILED", None, {})
        ]


def test_idle_poll_and_database_failure_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    from balagh.knowledge import embeddings

    async def check() -> None:
        stopped = asyncio.Event()
        service = Knowledge(Mock(), Mock(), Mock(), Path("."), prompt="fixture")
        monkeypatch.setattr(embeddings, "shared", Mock())
        monkeypatch.setattr(
            service,
            "process_one",
            AsyncMock(side_effect=[False, psycopg.OperationalError("fixture")]),
        )
        waits: list[float] = []

        async def wait_for(task: object, timeout: float) -> None:
            waits.append(timeout)
            if len(waits) == 2:
                stopped.set()
            assert asyncio.iscoroutine(task)
            task.close()
            raise TimeoutError

        monkeypatch.setattr(asyncio, "wait_for", wait_for)
        health: dict[str, bool] = {}
        await service.run(stopped, health)
        assert health["citizen"] is False
        assert waits == [0.5, 3.0]

    asyncio.run(check())


def test_question_notice_migration_and_delivery(postgres: dict[str, str]) -> None:
    run_migration(postgres, "upgrade", "head")
    run_migration(postgres, "downgrade", "0020")
    run_migration(postgres, "upgrade", "0021")
    tenant = seed(postgres)
    owner = make_conninfo(**postgres)
    with psycopg.connect(owner) as conn:
        conn.execute("CREATE ROLE worker_login LOGIN IN ROLE balagh_worker")
        citizen = new_id(
            conn,
            """INSERT INTO citizen_accounts(municipality_id,telegram_user_id)
            VALUES (%s,53) RETURNING id""",
            (tenant,),
        )
        conn.execute(
            """INSERT INTO knowledge_questions
            (municipality_id,citizen_id,update_id,question,attempts)
            VALUES (%s,%s,53,'synthetic',2)""",
            (tenant, citizen),
        )

    async def check() -> None:
        db = Database(make_conninfo(owner, user="worker_login"))
        telegram = LocalAdapters()
        knowledge = Knowledge(db, telegram, Mock(), Path("."))
        knowledge.answer = AsyncMock(side_effect=TimeoutError)  # type: ignore[method-assign]
        assert await knowledge.process_one(Mock(), "fixture")
        assert not telegram.deliveries
        consumer = Consumer(Jobs(db), telegram, telegram, Mock())
        assert await consumer.process_one(Queue.NOTIFICATION)
        assert not await consumer.process_one(Queue.NOTIFICATION)
        assert len(telegram.deliveries) == 1 and telegram.deliveries[0][0] == 53
        assert "/ask" in telegram.deliveries[0][1]

    asyncio.run(check())
    assert "Retained question notices" in migrate(postgres, "downgrade", "0020").stderr
