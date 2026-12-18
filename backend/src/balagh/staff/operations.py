"""Administrator projections. Never return job bodies, prompts, recipients or audit metadata."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from balagh.processing.usage import PERIOD, Controls, controls
from balagh.staff.admin import administrator, audit
from balagh.staff.auth import Staff

router = APIRouter(prefix="/staff/admin")

# A status event is current only until the next transition. The event UUID
# already forms the notification idempotency key. No payload access required.
RETRYABLE = """
    coalesce(j.last_error,'') NOT IN ('recipient_blocked','report_owner_mismatch',
        'invalid_notification_type','invalid_notification_payload')
    AND (j.notification_type='SUBMITTED' OR (j.notification_type='REPORT_STATUS' AND EXISTS (
        SELECT FROM report_status_history h
        WHERE h.municipality_id=j.municipality_id
          AND j.idempotency_key='REPORT_STATUS:'||h.id::text AND NOT EXISTS (
            SELECT FROM report_status_history newer WHERE newer.report_id=h.report_id
             AND newer.municipality_id=h.municipality_id AND newer.id<>h.id
             AND newer.created_at>=h.created_at))))
"""


@router.get("/operations")
async def operations(
    request: Request, service: Staff, offset: int = Query(0, ge=0, le=10000)
) -> DictRow:
    async with service.database.transaction() as conn:
        actor = await administrator(request, service, conn)
        tenant = actor.municipality_id
        dead = await (
            await conn.execute(
                f"""
            SELECT j.id,j.notification_type,j.attempt_count,j.created_at,
            CASE WHEN j.last_error IN ('rate_limited','upstream_http_error',
              'upstream_transport_error','provider_timeout','lease_expired','recipient_blocked',
              'report_owner_mismatch','invalid_notification_type','invalid_notification_payload')
              THEN j.last_error ELSE 'unknown' END AS error,
            ({RETRYABLE}) AS retryable
            FROM notification_jobs j WHERE j.municipality_id=%s AND j.status='DEAD'
            ORDER BY j.created_at,j.id LIMIT 26 OFFSET %s""",
                (tenant, offset),
            )
        ).fetchall()
        delivery = await (
            await conn.execute(
                """
            SELECT count(*) FILTER(WHERE status='SENT') AS sent,count(*) AS total
            FROM notification_jobs WHERE municipality_id=%s
            AND created_at>=now()-interval '7 days'""",
                (tenant,),
            )
        ).fetchone()
        agents = await (
            await conn.execute(
                """
            WITH activity AS (
              SELECT agent_name AS operation, status, attempt_count AS attempts,
                structured_result->>'model' AS model, duration_ms, error_code AS error
              FROM ai_agent_runs WHERE municipality_id=%s AND created_at>=now()-interval '7 days'
              UNION ALL
              SELECT job_type,status,attempt_count,NULL,last_duration_ms,last_error FROM ai_jobs
              WHERE municipality_id=%s AND created_at>=now()-interval '7 days'
              AND job_type='VLM'
            )
            SELECT operation,model,status,error,count(*) AS runs,sum(attempts) AS attempts,
              round(100.0*sum(count(*)) FILTER(WHERE status='FAILED') OVER(PARTITION BY operation)
                /sum(count(*)) OVER(PARTITION BY operation),1) AS failure_pct,
              percentile_disc(0.95) WITHIN GROUP(ORDER BY duration_ms) AS p95_ms
            FROM activity GROUP BY operation,model,status,error
            ORDER BY operation,runs DESC LIMIT 100
            """,
                (tenant, tenant),
            )
        ).fetchall()
        failures = await (
            await conn.execute(
                """
            SELECT j.report_id,r.reference,j.status,
                a.status AS outcome,j.finished_at
            FROM ai_jobs j JOIN reports r ON r.id=j.report_id
                AND r.municipality_id=j.municipality_id
            JOIN ai_analyses a ON a.id=j.analysis_id
            WHERE j.municipality_id=%s AND a.status IN ('PARTIAL','FAILED')
              AND NOT EXISTS (SELECT FROM ai_analyses n WHERE n.report_id=a.report_id
                  AND n.analysis_version>a.analysis_version)
            ORDER BY j.finished_at DESC,j.report_id LIMIT 25""",
                (tenant,),
            )
        ).fetchall()
        return dict(
            dead=dead[:25], more=len(dead) > 25, delivery=delivery, agents=agents, failures=failures
        )


class Recovery(BaseModel):
    attempts: int = Field(ge=0)
    action: Literal["archive", "retry"]


@router.post("/notifications/{job}", status_code=204)
async def recover(job: UUID, body: Recovery, request: Request, service: Staff) -> None:
    async with service.database.transaction() as conn:
        actor = await administrator(request, service, conn, write=True)
        retry = body.action == "retry"
        change = (
            ("status='PENDING',next_attempt_at=now(),max_attempts=attempt_count+3,last_error=NULL")
            if retry
            else "status='ARCHIVED'"
        )
        updated = await conn.execute(
            f"""UPDATE notification_jobs j SET {change}
            WHERE j.municipality_id=%s AND j.id=%s AND j.status='DEAD'
            AND j.attempt_count=%s AND ({RETRYABLE if retry else "true"})""",
            (actor.municipality_id, job, body.attempts),
        )
        if updated.rowcount != 1:
            raise HTTPException(409, "Unavailable or stale notification")
        await audit(
            conn,
            actor,
            "NOTIFICATION_REQUEUED" if retry else "NOTIFICATION_ARCHIVED",
            "NOTIFICATION",
            job,
        )


@router.get("/events")
async def events(
    request: Request,
    service: Staff,
    offset: int = Query(0, ge=0, le=10000),
    action: str = Query("", max_length=80, pattern=r"^[a-zA-Z0-9_]*$"),
) -> list[DictRow]:
    async with service.database.transaction() as conn:
        actor = await administrator(request, service, conn)
        return await (
            await conn.execute(
                """
            SELECT created_at,action,entity_type,actor_type FROM audit_logs
            WHERE municipality_id=%s AND starts_with(action,%s)
            ORDER BY created_at DESC,action,entity_type,actor_type LIMIT 26 OFFSET %s""",
                (actor.municipality_id, action.upper(), offset),
            )
        ).fetchall()


class ControlChange(BaseModel):
    previous: Controls
    updated: Controls


@router.put("/ai", status_code=204)
async def configure_ai(body: ControlChange, request: Request, service: Staff) -> None:
    async with service.database.transaction() as conn:
        actor = await administrator(request, service, conn, write=True)
        tenant = actor.municipality_id
        previous = await controls(conn, tenant, lock=True)
        if previous != body.previous:
            raise HTTPException(409, "Refresh municipal controls")
        await conn.execute(
            """INSERT INTO app_config(municipality_id,key,value,category,updated_by)
               VALUES (%s,'ai_controls',%s,'AI',%s)
               ON CONFLICT(municipality_id,key) DO UPDATE SET value=excluded.value,
               updated_by=excluded.updated_by""",
            (tenant, Jsonb(body.updated.model_dump()), actor.id),
        )
        await conn.execute(
            """INSERT INTO audit_logs(municipality_id,actor_type,actor_id,action,
            entity_type,entity_id,metadata) VALUES
            (%s,'STAFF',%s,'AI_CONTROLS_CHANGED','MUNICIPALITY',%s,%s)""",
            (tenant, actor.id, tenant, Jsonb(body.model_dump())),
        )


@router.get("/ai")
async def ai_usage(request: Request, service: Staff) -> DictRow:
    settings = request.app.state.settings
    async with service.database.transaction() as conn:
        actor = await administrator(request, service, conn)
        tenant = actor.municipality_id
        policy = await controls(conn, tenant)
        sample = await (
            await conn.execute(
                """SELECT sampled_at, sampled_at>now()-interval '3 minutes' AS fresh,
               capabilities-'questions_7d' AS capabilities,
               capabilities->'questions_7d' AS questions_7d,
               pending_questions,failed_questions
               FROM worker_health WHERE municipality_id=%s""",
                (tenant,),
            )
        ).fetchone()
        usage = await (
            await conn.execute(
                f"""WITH ledger AS (
               SELECT operation,provider,model,started_at,tokens,
               CASE WHEN outcome='RUNNING' AND started_at<now()-interval '10 minutes'
                    THEN 'INTERRUPTED' ELSE outcome END AS state,error_code
               FROM ai_executions WHERE municipality_id=%s AND started_at>={PERIOD})
               SELECT operation,provider,model,state,error_code,count(*) AS attempts,
                      sum(tokens) AS tokens, count(tokens) AS measured,max(started_at) AS latest
               FROM ledger GROUP BY operation,provider,model,state,error_code
               ORDER BY latest DESC""",
                (tenant,),
            )
        ).fetchall()
        used = sum(
            row["attempts"]
            for row in usage
            if row["provider"] == "groq" and row["state"] != "BLOCKED"
        )
        return dict(
            controls=policy.model_dump(),
            worker=sample,
            usage=usage,
            used=used,
            api=dict(
                analytics=settings.analytics_available,
                speech=bool(
                    settings.groq_asr_enabled
                    and settings.groq_api_key
                    and not settings.use_fixture_adapters
                ),
                citizen=settings.citizen_rag_enabled,
                analysis=bool(settings.report_analysis_enabled and settings.report_analysis_from),
            ),
        )
