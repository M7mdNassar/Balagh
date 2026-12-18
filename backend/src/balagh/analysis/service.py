import asyncio
import logging
from collections.abc import Callable
from datetime import datetime
from time import monotonic
from typing import TypedDict
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context
from psycopg import AsyncConnection
from psycopg import Error as DatabaseError
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb
from pydantic import ValidationError

from balagh.analysis.contracts import (
    AGENTS,
    AgentName,
    FixtureModel,
    Model,
    Result,
    Snapshot,
    location,
    validate,
)
from balagh.analysis.groq import GroqReview
from balagh.analysis.policy import enrich
from balagh.knowledge.service import Embedder
from balagh.processing.adapters import AdapterError
from balagh.processing.groq import ANALYSIS_MODEL
from balagh.processing.jobs import Claim, Jobs, Queue, while_leased
from balagh.processing.usage import execution

logger = logging.getLogger(__name__)

ENABLED = """
    EXISTS (SELECT FROM app_config cfg JOIN municipalities m ON m.id=cfg.municipality_id
            WHERE cfg.municipality_id=r.municipality_id AND m.is_active
              AND cfg.key='report_analysis_enabled' AND cfg.value='true'::jsonb)
"""


class GraphState(TypedDict):
    snapshot: Snapshot
    analysis_id: UUID
    claim: Claim
    triage: str
    priority: str
    location: str
    aggregate: str
    policy: DictRow | None


class LeaseLost(Exception):
    pass


async def enabled(connection: AsyncConnection[DictRow], tenant: UUID) -> bool:
    row = await (
        await connection.execute(
            """
            SELECT EXISTS (SELECT FROM app_config cfg
                JOIN municipalities m ON m.id=cfg.municipality_id
                WHERE cfg.municipality_id=%s AND m.is_active
                  AND cfg.key='report_analysis_enabled' AND cfg.value='true'::jsonb) AS enabled
            """,
            (tenant,),
        )
    ).fetchone()
    return bool(row and row["enabled"])


async def add_analysis(
    connection: AsyncConnection[DictRow],
    tenant: UUID,
    report_id: UUID,
    version: int,
    staff_id: UUID | None = None,
    request_key: UUID | None = None,
) -> DictRow:
    # The caller holds the report lock for version allocation.
    row = await (
        await connection.execute(
            """
            INSERT INTO ai_analyses
                (municipality_id,report_id,analysis_version,requested_by,request_key)
            VALUES (%s,%s,%s,%s,%s) RETURNING id,analysis_version,status
            """,
            (tenant, report_id, version, staff_id, request_key),
        )
    ).fetchone()
    assert row is not None
    await connection.execute(
        """
        INSERT INTO ai_jobs (municipality_id,report_id,analysis_id,job_type,idempotency_key)
        VALUES (%s,%s,%s,'ORCHESTRATION',%s)
        """,
        (tenant, report_id, row["id"], f"analysis:{row['id']}"),
    )
    return row


class Analysis:
    def __init__(
        self,
        jobs: Jobs,
        model: Model | None = None,
        *,
        eligible_from: datetime | None = None,
        encoder: Callable[[], Embedder] | None = None,
    ) -> None:
        self.encoder = encoder
        self.eligible_from = eligible_from
        self.jobs = jobs
        self.database = jobs.database
        self.model = model if model is not None else FixtureModel()
        graph = StateGraph(GraphState)
        graph.add_node("triage_node", self.triage_node)
        graph.add_node("priority_node", self.priority_node)
        graph.add_node("location_node", self.location_node)
        graph.add_node("aggregate", self.aggregate_node)
        for node in ("triage_node", "priority_node", "location_node"):
            graph.add_edge(START, node)
        graph.add_edge(["triage_node", "priority_node", "location_node"], "aggregate")
        graph.add_edge("aggregate", END)
        self.graph = graph.compile()

    async def reconcile(self) -> int:
        async with self.database.transaction() as connection:
            candidates = await (
                await connection.execute(
                    f"""
                    SELECT r.id,r.municipality_id FROM reports r
                    WHERE {ENABLED} AND r.received_at >= coalesce(%s::timestamptz, '-infinity')
                      AND NOT EXISTS (SELECT FROM ai_analyses a WHERE a.report_id=r.id)
                      AND (
                        EXISTS (SELECT FROM app_config c WHERE c.municipality_id=r.municipality_id
                          AND c.key='ai_controls' AND c.value->'disabled' ? 'vision')
                        OR NOT EXISTS (
                          SELECT FROM report_attachments a
                          LEFT JOIN ai_jobs j ON j.attachment_id=a.id
                          WHERE a.report_id=r.id AND a.media_type='IMAGE'
                            AND (j.id IS NULL OR j.status NOT IN ('SUCCEEDED','FAILED','CANCELLED'))
                        )
                      )
                    ORDER BY r.received_at,r.id LIMIT 25 FOR UPDATE OF r SKIP LOCKED
                    """,
                    (self.eligible_from,),
                )
            ).fetchall()
            for report in candidates:
                # Recheck after lock acquisition under READ COMMITTED.
                exists = await (
                    await connection.execute(
                        "SELECT 1 FROM ai_analyses WHERE report_id=%s LIMIT 1", (report["id"],)
                    )
                ).fetchone()
                if not exists:
                    await add_analysis(connection, report["municipality_id"], report["id"], 1)
            return len(candidates)

    async def _lock_claim(self, connection: AsyncConnection[DictRow], claim: Claim) -> DictRow:
        job = await (
            await connection.execute(
                """
            SELECT * FROM ai_jobs WHERE id=%s AND lease_owner=%s
                AND lease_expires_at>clock_timestamp() AND job_type='ORCHESTRATION'
            FOR UPDATE
            """,
                (claim.job_id, claim.token),
            )
        ).fetchone()
        if job is None:
            raise LeaseLost
        return job

    async def _load_state(self, claim: Claim) -> GraphState | None:
        async with self.database.transaction() as connection:
            job = await self._lock_claim(connection, claim)
            analysis = await (
                await connection.execute(
                    "SELECT snapshot FROM ai_analyses WHERE id=%s", (job["analysis_id"],)
                )
            ).fetchone()
            assert analysis is not None
            report = await (
                await connection.execute(
                    f"""
                SELECT r.id AS report_id,r.municipality_id,r.description,r.category_id,r.priority,
                       r.current_department_id,
                       r.area,r.location_text,r.location_confidence,r.latitude,r.longitude,
                       ({ENABLED} AND r.received_at >= coalesce(%s::timestamptz,
                  '-infinity')) AS enabled FROM reports r
                WHERE r.id=%s AND r.municipality_id=%s
                """,
                    (self.eligible_from, job["report_id"], job["municipality_id"]),
                )
            ).fetchone()
            assert report is not None
            if not report.pop("enabled"):
                return None
            if analysis["snapshot"] is None:
                categories = await (
                    await connection.execute(
                        """
                    SELECT c.id,c.name,COALESCE(jsonb_object_agg(d.id,d.name)
                        FILTER (WHERE d.id IS NOT NULL),'{}'::jsonb) AS departments
                    FROM issue_categories c LEFT JOIN category_department_mappings cm
                        ON cm.category_id=c.id AND cm.municipality_id=c.municipality_id
                    LEFT JOIN departments d ON d.id=cm.department_id
                        AND d.municipality_id=c.municipality_id AND d.is_active
                    WHERE c.municipality_id=%s AND c.is_active GROUP BY c.id ORDER BY c.id
                    """,
                        (job["municipality_id"],),
                    )
                ).fetchall()
                images = await (
                    await connection.execute(
                        """
                    SELECT a.id,i.description FROM report_attachments a LEFT JOIN image_analyses i
                        ON i.attachment_id=a.id AND i.municipality_id=a.municipality_id
                    WHERE a.report_id=%s AND a.municipality_id=%s AND a.media_type='IMAGE'
                    ORDER BY a.display_order,a.id
                    """,
                        (job["report_id"], job["municipality_id"]),
                    )
                ).fetchall()
                present = [image for image in images if image["description"] is not None]
                snapshot = Snapshot.model_validate(
                    {
                        **report,
                        "categories": categories,
                        "images": present,
                        "missing_images": len(images) - len(present),
                    }
                )
                await connection.execute(
                    "UPDATE ai_analyses SET snapshot=%s WHERE id=%s",
                    (Jsonb(snapshot.model_dump(mode="json")), job["analysis_id"]),
                )
            else:
                snapshot = Snapshot.model_validate(analysis["snapshot"])
        return {
            "snapshot": snapshot,
            "analysis_id": job["analysis_id"],
            "claim": claim,
            "triage": "",
            "priority": "",
            "location": "",
            "aggregate": "",
            "policy": None,
        }

    async def triage_node(self, state: GraphState) -> dict[str, str]:
        return {"triage": await self._agent(state, "triage")}

    async def priority_node(self, state: GraphState) -> dict[str, str]:
        return {"priority": await self._agent(state, "priority")}

    async def location_node(self, state: GraphState) -> dict[str, str]:
        return {"location": await self._agent(state, "location")}

    async def aggregate_node(self, state: GraphState) -> DictRow:
        # Publication is transactional with the job outcome after the graph returns.
        if any(state[agent] == "RETRY_PENDING" for agent in AGENTS):
            return {"aggregate": "RETRY_PENDING"}
        context = None
        if self.encoder and "SUCCEEDED" in (state["triage"], state["priority"]):
            context = await enrich(
                self.database, state["snapshot"], self.encoder, state["analysis_id"]
            )
        return {"aggregate": "COMPLETE", "policy": context}

    async def _agent(self, state: GraphState, name: AgentName) -> str:
        claim = state["claim"]
        async with self.database.transaction() as connection:
            job = await self._lock_claim(connection, claim)
            row = await (
                await connection.execute(
                    """
                INSERT INTO ai_agent_runs
                    (municipality_id,report_id,analysis_id,agent_name,status,attempt_count)
                VALUES (%s,%s,%s,%s,'RUNNING',1)
                ON CONFLICT (analysis_id,agent_name) DO UPDATE SET
                    status='RUNNING',attempt_count=ai_agent_runs.attempt_count+1
                WHERE ai_agent_runs.status IN ('RUNNING','RETRY_PENDING')
                    AND ai_agent_runs.attempt_count<3
                RETURNING attempt_count
                """,
                    (job["municipality_id"], job["report_id"], job["analysis_id"], name),
                )
            ).fetchone()
            if row is None:
                previous = await (
                    await connection.execute(
                        "SELECT status FROM ai_agent_runs WHERE analysis_id=%s AND agent_name=%s",
                        (job["analysis_id"], name),
                    )
                ).fetchone()
                assert previous is not None
                return "SUCCEEDED" if previous["status"] == "SUCCEEDED" else "FAILED"
        started = monotonic()
        snapshot = state["snapshot"]
        error = None
        result = None
        retry = True
        try:
            async with asyncio.timeout(20):
                async with execution(
                    self.database,
                    snapshot.municipality_id,
                    state["analysis_id"],
                    name,
                    ANALYSIS_MODEL,
                    enabled=name != "location" and isinstance(self.model, GroqReview),
                ):
                    if name == "triage":
                        result = Result.model_validate(await self.model.triage(snapshot))
                    elif name == "priority":
                        result = Result.model_validate(await self.model.priority(snapshot))
                    else:
                        result = location(snapshot)
                    result = validate(name, snapshot, result)
        except TimeoutError:
            error = "provider_timeout"
        except (ValueError, ValidationError):
            error = "invalid_provider_output"
        except AdapterError as failure:
            # The adapter's raw message is never retained.
            error = (
                failure.code
                if failure.code
                in {"rate_limited", "invalid_provider_output", "provider_timeout", "monthly_limit"}
                else "provider_unavailable"
            )
            retry = failure.transient
        status = (
            ("RETRY_PENDING" if retry and row["attempt_count"] < 3 else "FAILED")
            if error
            else "SUCCEEDED"
        )
        async with self.database.transaction() as connection:
            await self._lock_claim(connection, claim)
            await connection.execute(
                """
                UPDATE ai_agent_runs SET status=%s,structured_result=%s,error_code=%s,duration_ms=%s
                WHERE analysis_id=%s AND agent_name=%s
                """,
                (
                    status,
                    Jsonb(result.model_dump(mode="json")) if result and not error else None,
                    error,
                    int((monotonic() - started) * 1000),
                    state["analysis_id"],
                    name,
                ),
            )
        return status

    async def _publish(
        self,
        connection: AsyncConnection[DictRow],
        job: DictRow,
        reason: str | None,
        policy: DictRow | None = None,
    ) -> None:
        analysis_id = job["analysis_id"]
        await connection.execute(
            """
            UPDATE ai_agent_runs SET status='FAILED',error_code=COALESCE(error_code,%s)
            WHERE analysis_id=%s AND status IN ('RUNNING','RETRY_PENDING')
            """,
            (reason or "attempts_exhausted", analysis_id),
        )
        successful = await (
            await connection.execute(
                "SELECT * FROM ai_agent_runs WHERE analysis_id=%s AND status='SUCCEEDED'",
                (analysis_id,),
            )
        ).fetchall()
        if reason == "analysis_disabled":
            successful = []
        analysis = await (
            await connection.execute(
                "SELECT snapshot FROM ai_analyses WHERE id=%s AND status='PENDING' FOR UPDATE",
                (analysis_id,),
            )
        ).fetchone()
        if analysis is None:
            return
        inputs = analysis["snapshot"] or {}
        providers = {"policy": policy} if policy else {}
        summary = None
        for node in successful:
            result = node["structured_result"]
            if node["agent_name"] == "triage":
                summary = result.get("summary")
            providers[node["agent_name"]] = {
                "provider": result["provider"],
                "model": result["model"],
            }
            for item in result["suggestions"]:
                expected = {
                    "CATEGORY_CHECK": str(inputs["category_id"]),
                    "PRIORITY": inputs.get("priority"),
                }.get(item["kind"])
                await connection.execute(
                    """
                    INSERT INTO ai_suggestions
                        (municipality_id,report_id,analysis_id,agent_run_id,suggestion_type,
                         value,expected_value,reason,evidence,uncertainty,provider,model)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    """,
                    (
                        job["municipality_id"],
                        job["report_id"],
                        analysis_id,
                        node["id"],
                        item["kind"],
                        item["value"],
                        expected,
                        item["reason"],
                        Jsonb(item["evidence"]),
                        item["uncertainty"],
                        result["provider"],
                        result["model"],
                    ),
                )
        status = (
            "COMPLETE"
            if len(successful) == len(AGENTS)
            else ("PARTIAL" if successful else "FAILED")
        )
        await connection.execute(
            """
            UPDATE ai_analyses SET status=%s,finished_at=now(),snapshot=NULL,summary_text=%s
            WHERE id=%s
            """,
            (
                status,
                "\n".join(
                    filter(
                        None,
                        (
                            summary,
                            "تعذر وصف صورة أو أكثر" if inputs.get("missing_images") else None,
                        ),
                    )
                )
                or None,
                analysis_id,
            ),
        )
        await connection.execute(
            """
            UPDATE ai_jobs SET status=%s,finished_at=now(),lease_owner=NULL,lease_expires_at=NULL,
                last_error=%s,provider_metadata=%s WHERE id=%s
            """,
            ("FAILED" if status == "FAILED" else "SUCCEEDED", reason, Jsonb(providers), job["id"]),
        )
        logger.info("analysis_finished job_id=%s status=%s", job["id"], status)

    async def _finish(
        self, claim: Claim, reason: str | None = None, policy: DictRow | None = None
    ) -> None:
        async with self.database.transaction() as connection:
            job = await self._lock_claim(connection, claim)
            retry = await (
                await connection.execute(
                    """
                SELECT COALESCE(bool_or(status='RETRY_PENDING'),false) AS retry,
                       COALESCE(bool_or(error_code='rate_limited'),false) AS rate_limited
                FROM ai_agent_runs WHERE analysis_id=%s
                """,
                    (job["analysis_id"],),
                )
            ).fetchone()
            assert retry is not None
            if (
                (retry["retry"] or reason in {"provider_timeout", "analysis_execution_error"})
                and reason != "analysis_disabled"
                and job["attempt_count"] < job["max_attempts"]
            ):
                delay = max(10 * (2 ** (claim.attempt - 1)), 60 if retry["rate_limited"] else 0)
                await connection.execute(
                    """
                    UPDATE ai_jobs SET status='RETRY_PENDING',last_error=%s,
                      run_after=now()+%s*interval '1 second',lease_owner=NULL,lease_expires_at=NULL
                    WHERE id=%s
                    """,
                    (reason or "agent_retry", delay, job["id"]),
                )
            else:
                await self._publish(connection, job, reason, policy)

    async def finalize_expired(self) -> None:
        """Publish durable partial results when the last worker claim was abandoned."""
        async with self.database.transaction() as connection:
            rows = await (
                await connection.execute(
                    """
                SELECT j.* FROM ai_jobs j JOIN ai_analyses a ON a.id=j.analysis_id
                WHERE j.status='FAILED' AND a.status='PENDING'
                ORDER BY j.id LIMIT 10 FOR UPDATE OF j SKIP LOCKED
                """
                )
            ).fetchall()
            for job in rows:
                await self._publish(connection, job, "lease_expired")

    async def _execute(self, claim: Claim) -> tuple[str | None, DictRow | None]:
        state = await self._load_state(claim)
        if state is None:
            return "analysis_disabled", None
        with tracing_context(enabled=False):
            output = await self.graph.ainvoke(state)
        return ("agent_retry" if output["aggregate"] == "RETRY_PENDING" else None), output["policy"]

    async def process_one(self) -> bool:
        claim = await self.jobs.claim(Queue.IMAGE, job_type="ORCHESTRATION")
        if claim is None:
            return False
        policy = None
        try:
            try:
                reason, policy = await while_leased(self.jobs, claim, self._execute(claim))
            except TimeoutError:
                reason = "provider_timeout"
            except (AdapterError, DatabaseError, LeaseLost):
                raise
            except Exception as error:
                logger.warning(
                    "analysis_execution_error job_id=%s error=%s",
                    claim.job_id,
                    type(error).__name__,
                )
                reason = "analysis_execution_error"
            await self._finish(claim, reason, policy)
        except LeaseLost:
            logger.info("analysis_lease_lost job_id=%s", claim.job_id)
        except AdapterError as error:
            if error.code != "lease_lost":
                raise
        return True
