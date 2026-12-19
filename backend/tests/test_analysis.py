import asyncio
from uuid import UUID

import psycopg
import pytest
from psycopg.conninfo import make_conninfo
from test_database_baseline import new_id, run_migration

from balagh.analysis.contracts import FixtureModel, Result, Snapshot, Suggestion
from balagh.analysis.service import Analysis, LeaseLost
from balagh.processing.adapters import AdapterError
from balagh.processing.database import Database
from balagh.processing.jobs import Jobs, Queue


def seed_report(connection: psycopg.Connection, *, with_image: bool = False) -> tuple[UUID, UUID]:
    tenant = new_id(
        connection,
        """
        INSERT INTO municipalities(name,code) VALUES ('Pilot','pilot') RETURNING id
        """,
        (),
    )
    citizen = new_id(
        connection,
        """
        INSERT INTO citizen_accounts(municipality_id,telegram_user_id) VALUES (%s,505)
        RETURNING id
        """,
        (tenant,),
    )
    category = new_id(
        connection,
        """
        INSERT INTO issue_categories(municipality_id,name,slug,review_target_hours,
            resolution_target_hours) VALUES (%s,'Water','water',24,48) RETURNING id
        """,
        (tenant,),
    )
    connection.execute(
        """
        INSERT INTO app_config(municipality_id,key,value,category)
        VALUES (%s,'report_analysis_enabled','true','ai')
        """,
        (tenant,),
    )
    report = new_id(
        connection,
        """
        INSERT INTO reports(municipality_id,citizen_id,category_id,reference,description,
            input_method,status,client_nonce) VALUES (%s,%s,%s,'Fixture','بلاغ عن مياه',
            'TEXT','SUBMITTED',gen_random_uuid()) RETURNING id
        """,
        (tenant, citizen, category),
    )
    if with_image:
        connection.execute(
            """
            INSERT INTO report_attachments(municipality_id,report_id,storage_path,media_type,
                mime_type,file_size,display_order)
            VALUES (%s,%s,'private/fixture','IMAGE','image/jpeg',12,1)
            """,
            (tenant, report),
        )
    return tenant, report


def test_hosted_triage_uses_scoped_evidence_and_existing_call() -> None:
    from unittest.mock import AsyncMock
    from uuid import uuid4

    from balagh.analysis.contracts import Category, ImageEvidence
    from balagh.analysis.groq import GroqReview
    from balagh.processing.groq import ANALYSIS_MODEL

    category = Category(id=uuid4(), name="طرق", departments={uuid4(): "الأشغال"})
    image = ImageEvidence(id=uuid4(), description="حفرة")
    snapshot = Snapshot(
        report_id=uuid4(),
        municipality_id=uuid4(),
        category_id=category.id,
        categories=[category],
        images=[image],
        description="حفرة في الشارع",
        priority=None,
        area=None,
        location_text=None,
        location_confidence=None,
        latitude=None,
        longitude=None,
    )
    model = AsyncMock()
    model.structured.return_value = (
        '{"summary":"حفرة في الشارع","suggestions":[{"kind":"DEPARTMENT","value":"d1",'
        '"reason":"تحقق من عمق الحفرة","evidence":["image:1"],"uncertainty":"HIGH"}]}'
    )
    result = asyncio.run(GroqReview(model).triage(snapshot))
    model.structured.assert_awaited_once()
    call = model.structured.await_args.kwargs
    assert call["model"] == ANALYSIS_MODEL and str(image.id) not in str(call["content"])
    assert result.summary == snapshot.description
    assert result.suggestions[0].evidence == [f"image:{image.id}"]
    model.structured.return_value = model.structured.return_value.replace("image:1", "image:2")
    with pytest.raises(AdapterError):
        asyncio.run(GroqReview(model).triage(snapshot))

    model.structured.return_value = (
        '{"suggestions":[{"kind":"PRIORITY","value":"CRITICAL","reason":"خطر",'
        '"evidence":["category"],"uncertainty":"LOW"}]}'
    )
    with pytest.raises(AdapterError) as invalid:
        asyncio.run(GroqReview(model).priority(snapshot))
    assert not invalid.value.transient
    model.structured.return_value = model.structured.return_value.replace("category", "description")
    assert asyncio.run(GroqReview(model).priority(snapshot)).suggestions[0].value == "CRITICAL"


def test_analysis_revision_round_trip(postgres: dict[str, str]) -> None:
    run_migration(postgres, "upgrade", "0002")
    assert "CREATE TABLE public.ai_analyses" in run_migration(
        postgres, "upgrade", "0002:0003", "--sql"
    )
    run_migration(postgres, "upgrade", "0003")
    run_migration(postgres, "downgrade", "0002")
    run_migration(postgres, "upgrade", "0003")
    with psycopg.connect(make_conninfo(**postgres)) as connection:
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == ("0003",)
        assert connection.execute("""
            SELECT metadata->>'direction' FROM audit_logs
            WHERE metadata->>'revision'='0003' ORDER BY created_at
        """).fetchall() == [("upgrade",), ("downgrade",), ("upgrade",)]


class FailingPriority(FixtureModel):
    def __init__(self) -> None:
        self.triage_calls = 0
        self.priority_calls = 0

    async def triage(self, snapshot: Snapshot) -> Result:
        self.triage_calls += 1
        result = await super().triage(snapshot)
        result.summary = "حفرة في الطريق"
        return result

    async def priority(self, snapshot: Snapshot) -> Result:
        self.priority_calls += 1
        if self.priority_calls == 1:
            return Result(
                provider="fixture",
                model="invalid",
                suggestions=[
                    Suggestion(
                        kind="PRIORITY",
                        value="INVALID",
                        reason="fixture",
                        evidence=["description"],
                        uncertainty="LOW",
                    )
                ],
            )
        if self.priority_calls == 2:
            raise RuntimeError("fixture adapter exception")
        raise AdapterError("rate_limited")


def test_worker_recovers_partial_analyses_without_repeating_success(
    postgres: dict[str, str],
) -> None:
    run_migration(postgres, "upgrade", "head")
    dsn = make_conninfo(**postgres)
    with psycopg.connect(dsn) as connection:
        _, report = seed_report(connection, with_image=True)
    jobs = Jobs(Database(dsn))
    model = FailingPriority()
    service = Analysis(jobs, model)

    async def check() -> None:
        assert await service.reconcile() == 0
        assert await jobs.reconcile_images(report) == 1
        image = await jobs.claim(Queue.IMAGE)
        assert image
        assert await jobs.finish(image, error=AdapterError("fixture_failed", transient=False))
        await asyncio.gather(service.reconcile(), service.reconcile())
        assert await service.reconcile() == 0
        assert await jobs.claim(Queue.IMAGE) is None
        assert await service.process_one()
        assert model.triage_calls == 1
        for _ in range(2):
            async with jobs.database.transaction() as connection:
                await connection.execute(
                    "UPDATE ai_jobs SET run_after=now() WHERE job_type='ORCHESTRATION'"
                )
            assert await Analysis(jobs, model).process_one()

    asyncio.run(check())
    assert model.triage_calls == 1 and model.priority_calls == 3
    with psycopg.connect(dsn) as connection:
        assert connection.execute("SELECT status,summary_text FROM ai_analyses").fetchone() == (
            "PARTIAL",
            "حفرة في الطريق\nتعذر وصف صورة أو أكثر",
        )
        assert connection.execute("SELECT status,priority FROM reports").fetchone() == (
            "SUBMITTED",
            None,
        )
        assert connection.execute("SELECT count(*) FROM notification_jobs").fetchone() == (0,)
        assert connection.execute("""
            SELECT agent_name,attempt_count FROM ai_agent_runs ORDER BY agent_name
        """).fetchall() == [("location", 1), ("priority", 3), ("triage", 1)]


def test_expired_final_claim_preserves_durable_progress(postgres: dict[str, str]) -> None:
    run_migration(postgres, "upgrade", "head")
    dsn = make_conninfo(**postgres)
    with psycopg.connect(dsn) as connection:
        seed_report(connection)
    jobs = Jobs(Database(dsn))
    service = Analysis(jobs)

    async def exercise() -> None:
        assert await service.reconcile() == 1
        claim = await jobs.claim(Queue.IMAGE, job_type="ORCHESTRATION")
        assert claim is not None
        state = await service._load_state(claim)
        assert state is not None
        assert await service._agent(state, "location") == "SUCCEEDED"
        async with jobs.database.transaction() as connection:
            await connection.execute(
                "UPDATE ai_jobs SET attempt_count=max_attempts,lease_expires_at=now()"
            )
        await jobs.recover()
        with pytest.raises(LeaseLost):
            await service._finish(claim)
        await Analysis(jobs).finalize_expired()

    asyncio.run(exercise())
    with psycopg.connect(dsn) as connection:
        assert connection.execute("SELECT status FROM ai_analyses").fetchone() == ("PARTIAL",)
        assert connection.execute("SELECT suggestion_type FROM ai_suggestions").fetchall() == [
            ("LOCATION",)
        ]
