from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, Request
from psycopg import AsyncConnection
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from balagh.analysis.policy import resolve
from balagh.analysis.service import add_analysis, enabled
from balagh.core.config import Settings
from balagh.staff.auth import Actor, Staff
from balagh.staff.reports import authorized_report

router = APIRouter(prefix="/staff")
REVIEW_STATES = {"SUBMITTED", "UNDER_REVIEW", "NEEDS_INFORMATION"}
Decision = Literal["APPLIED", "DISMISSED"]


class DecisionInput(BaseModel):
    reason: str | None = Field(default=None, max_length=800, pattern=r"^[^\x00]*$")


def runtime_enabled(request: Request, report: DictRow) -> bool:
    settings: Settings = request.app.state.settings
    return settings.report_analysis_enabled and (
        settings.use_fixture_adapters
        or (
            settings.report_analysis_from is not None
            and report["received_at"] >= settings.report_analysis_from
        )
    )


@router.get("/reports/{report_id}/analysis")
async def analyses(report_id: UUID, request: Request, service: Staff) -> DictRow:
    async with service.database.transaction() as connection:
        actor = await service.actor(request, connection)
        report = await authorized_report(connection, actor, report_id)
        rows = await (
            await connection.execute(
                """
            SELECT a.id,a.analysis_version,a.status,a.summary_text,a.created_at,a.finished_at,
                   j.status AS job_status,j.last_error,j.provider_metadata->'policy' AS policy,
                   COALESCE((SELECT jsonb_agg(jsonb_build_object(
                       'name', n.agent_name, 'status', n.status, 'attempts', n.attempt_count,
                       'error', n.error_code, 'duration_ms', n.duration_ms
                   ) ORDER BY n.agent_name) FROM ai_agent_runs n
                   WHERE n.analysis_id=a.id), '[]'::jsonb) AS agents
            FROM ai_analyses a JOIN ai_jobs j ON j.analysis_id=a.id
            WHERE a.report_id=%s AND a.municipality_id=%s ORDER BY a.analysis_version DESC
            LIMIT 20
            """,
                (report_id, actor.municipality_id),
            )
        ).fetchall()
        await resolve(connection, actor, report["current_department_id"], rows)
        is_enabled = runtime_enabled(request, report) and await enabled(
            connection, actor.municipality_id
        )
        settings: Settings = request.app.state.settings
        reason = "available"
        if not settings.report_analysis_enabled:
            reason = "runtime_disabled"
        elif not settings.use_fixture_adapters and settings.report_analysis_from is None:
            reason = "unconfigured"
        elif not runtime_enabled(request, report):
            reason = "historical"
        elif not is_enabled:
            reason = "municipal_pause"
        elif not rows:
            reason = "no_job"
        elif rows[0]["last_error"] == "monthly_limit":
            reason = "monthly_limit"
        elif rows[0]["job_status"] in {"PENDING", "RUNNING", "RETRY_PENDING"}:
            if (
                not settings.use_fixture_adapters
                and not await (
                    await connection.execute(
                        """SELECT 1 FROM worker_health WHERE municipality_id=%s
                AND sampled_at>now()-interval '3 minutes'
                AND capabilities->>'analysis'='true'""",
                        (actor.municipality_id,),
                    )
                ).fetchone()
            ):
                reason = "worker_unavailable"
    return {"enabled": is_enabled, "availability": reason, "analyses": rows}


@router.post("/reports/{report_id}/reanalyze", status_code=202)
async def reanalyze(
    report_id: UUID,
    request: Request,
    service: Staff,
    request_key: Annotated[UUID, Header(alias="Idempotency-Key")],
) -> DictRow:
    async with service.database.transaction() as connection:
        actor = await service.actor(request, connection, write=True)
        report = await authorized_report(connection, actor, report_id, lock=True)
        replay = await (
            await connection.execute(
                """
            SELECT id,analysis_version,status FROM ai_analyses
            WHERE report_id=%s AND requested_by=%s AND request_key=%s
            """,
                (report_id, actor.id, request_key),
            )
        ).fetchone()
        if replay:
            return replay
        if not runtime_enabled(request, report) or not await enabled(
            connection, actor.municipality_id
        ):
            raise HTTPException(409, "Report analysis is disabled")
        latest = await (
            await connection.execute(
                """
            SELECT analysis_version,status FROM ai_analyses WHERE report_id=%s
            ORDER BY analysis_version DESC LIMIT 1
            """,
                (report_id,),
            )
        ).fetchone()
        if latest is None or latest["status"] == "PENDING":
            raise HTTPException(409, "Initial or active report analysis is pending")
        return await add_analysis(
            connection,
            actor.municipality_id,
            report_id,
            latest["analysis_version"] + 1,
            actor.id,
            request_key,
        )


def permissions(actor: Actor, report: DictRow, row: DictRow, *, current: bool) -> tuple[bool, bool]:
    if not current or row["status"] != "PENDING":
        return False, False
    critical = row["suggestion_type"] == "PRIORITY" and row["value"] == "CRITICAL"
    if actor.role == "EMPLOYEE":
        return False, not critical
    can_apply = (
        row["suggestion_type"] == "CATEGORY_CHECK" and report["status"] in REVIEW_STATES
    ) or (row["suggestion_type"] == "PRIORITY" and report["status"] not in {"CLOSED", "REJECTED"})
    return can_apply, True


@router.get("/reports/{report_id}/suggestions")
async def suggestions(
    report_id: UUID,
    request: Request,
    service: Staff,
    version: int | None = Query(default=None, ge=1),
) -> list[DictRow]:
    async with service.database.transaction() as connection:
        actor = await service.actor(request, connection)
        report = await authorized_report(connection, actor, report_id)
        latest_row = await (
            await connection.execute(
                "SELECT max(analysis_version) AS version FROM ai_analyses WHERE report_id=%s",
                (report_id,),
            )
        ).fetchone()
        assert latest_row is not None
        latest = latest_row["version"]
        if latest is None:
            return []
        selected = version if version is not None else latest
        rows = await (
            await connection.execute(
                """
            SELECT s.id,s.suggestion_type,s.value,s.status,s.reason,s.evidence,s.uncertainty,
                s.provider,s.model,a.analysis_version,s.expected_value,
                COALESCE(cat.name, dept.name, s.value) AS value_label,
                d.decision,d.previous_value,d.new_value,d.created_at AS decided_at,
                d.reason AS decision_reason,staff.full_name AS decided_by
            FROM ai_suggestions s JOIN ai_analyses a ON a.id=s.analysis_id
            LEFT JOIN issue_categories cat ON cat.municipality_id=s.municipality_id
                AND s.suggestion_type='CATEGORY_CHECK' AND cat.id::text=s.value
            LEFT JOIN departments dept ON dept.municipality_id=s.municipality_id
                AND s.suggestion_type='DEPARTMENT' AND dept.id::text=s.value
            LEFT JOIN ai_suggestion_decisions d ON d.suggestion_id=s.id
            LEFT JOIN staff_accounts staff ON staff.id=d.staff_id
            WHERE s.report_id=%s AND s.municipality_id=%s AND a.analysis_version=%s
            ORDER BY s.suggestion_type,s.id
            """,
                (report_id, actor.municipality_id, selected),
            )
        ).fetchall()
        for row in rows:
            expected = row.pop("expected_value")
            kind = row["suggestion_type"]
            row["stale"] = (
                (kind == "PRIORITY" and expected != report["priority"])
                or (kind == "CATEGORY_CHECK" and expected != str(report["category_id"]))
                or (
                    kind == "LOCATION"
                    and row["value"] != (report["location_confidence"] or "UNKNOWN")
                )
            )
            row["can_apply"], row["can_dismiss"] = permissions(
                actor, report, row, current=selected == latest
            )
            if row["stale"]:
                row["can_apply"] = False
        return rows


async def apply_value(
    connection: AsyncConnection[DictRow], report: DictRow, row: DictRow
) -> tuple[str | None, str]:
    if row["suggestion_type"] == "CATEGORY_CHECK":
        before = str(report["category_id"])
        category = await (
            await connection.execute(
                """
            SELECT id FROM issue_categories WHERE id::text=%s AND municipality_id=%s
              AND is_active FOR SHARE
            """,
                (row["value"], report["municipality_id"]),
            )
        ).fetchone()
        if category is None or row["expected_value"] != before:
            raise HTTPException(409, "Category suggestion is stale")
        if before != row["value"]:
            await connection.execute(
                "UPDATE reports SET category_id=%s,version=version+1 WHERE id=%s",
                (category["id"], report["id"]),
            )
    else:
        before = report["priority"]
        if row["expected_value"] != before or row["value"] not in {
            "LOW",
            "MEDIUM",
            "HIGH",
            "CRITICAL",
        }:
            raise HTTPException(409, "Priority suggestion is stale")
        if before != row["value"]:
            await connection.execute(
                "UPDATE reports SET priority=%s,version=version+1 WHERE id=%s",
                (row["value"], report["id"]),
            )
    return before, str(row["value"])


async def decide(
    suggestion_id: UUID,
    body: DecisionInput,
    request: Request,
    service: Staff,
    decision: Decision,
) -> DictRow:
    async with service.database.transaction() as connection:
        actor = await service.actor(request, connection, write=True)
        subject = await (
            await connection.execute(
                "SELECT report_id FROM ai_suggestions WHERE id=%s AND municipality_id=%s",
                (suggestion_id, actor.municipality_id),
            )
        ).fetchone()
        if subject is None:
            raise HTTPException(404, "Suggestion unavailable")
        report = await authorized_report(connection, actor, subject["report_id"], lock=True)
        row = await (
            await connection.execute(
                """
            SELECT s.*,a.analysis_version,
              a.analysis_version=(SELECT max(analysis_version) FROM ai_analyses
                                  WHERE report_id=s.report_id) AS current
            FROM ai_suggestions s JOIN ai_analyses a ON a.id=s.analysis_id
            WHERE s.id=%s FOR UPDATE OF s
            """,
                (suggestion_id,),
            )
        ).fetchone()
        assert row is not None
        if not row["current"] or row["status"] != "PENDING":
            raise HTTPException(409, "Suggestion is no longer current and pending")
        can_apply, can_dismiss = permissions(actor, report, row, current=True)
        if not (can_apply if decision == "APPLIED" else can_dismiss):
            raise HTTPException(403, "Suggestion action denied")
        if decision == "APPLIED":
            previous, new = await apply_value(connection, report, row)
        else:
            # Record the value at dismissal, without copying location text or coordinates.
            department = report["current_department_id"]
            previous = {
                "CATEGORY_CHECK": str(report["category_id"]),
                "DEPARTMENT": str(department) if department else None,
                "PRIORITY": report["priority"],
                "LOCATION": report["location_confidence"],
            }.get(row["suggestion_type"])
            new = None
        await connection.execute(
            "UPDATE ai_suggestions SET status=%s WHERE id=%s", (decision, suggestion_id)
        )
        written = await (
            await connection.execute(
                """
            INSERT INTO ai_suggestion_decisions
                (municipality_id,report_id,suggestion_id,staff_id,decision,
                 previous_value,new_value,reason)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING created_at AS decided_at
            """,
                (
                    actor.municipality_id,
                    report["id"],
                    suggestion_id,
                    actor.id,
                    decision,
                    previous,
                    new,
                    body.reason,
                ),
            )
        ).fetchone()
        assert written is not None
        await connection.execute(
            """
            INSERT INTO audit_logs (municipality_id,actor_type,actor_id,action,
                                    entity_type,entity_id,metadata)
            VALUES (%s,'STAFF',%s,%s,'AI_SUGGESTION',%s,%s)
            """,
            (
                actor.municipality_id,
                actor.id,
                f"SUGGESTION_{decision}",
                suggestion_id,
                Jsonb(
                    {
                        "report_id": str(report["id"]),
                        "analysis_version": row["analysis_version"],
                        "previous_value": previous,
                        "new_value": new,
                    }
                ),
            ),
        )
    outcome = {
        "suggestion_id": suggestion_id,
        "decision": decision,
        "decided_by": actor.id,
        **written,
    }
    if decision == "APPLIED":
        outcome.update(applied_by=actor.id, applied_at=written["decided_at"])
    return outcome


@router.post("/suggestions/{suggestion_id}/apply")
async def apply(
    suggestion_id: UUID, body: DecisionInput, request: Request, service: Staff
) -> DictRow:
    return await decide(suggestion_id, body, request, service, "APPLIED")


@router.post("/suggestions/{suggestion_id}/dismiss")
async def dismiss(
    suggestion_id: UUID, body: DecisionInput, request: Request, service: Staff
) -> DictRow:
    return await decide(suggestion_id, body, request, service, "DISMISSED")
