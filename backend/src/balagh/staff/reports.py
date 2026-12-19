import re
from collections.abc import AsyncIterator
from datetime import date
from typing import Literal
from uuid import UUID

import httpx2 as http
from fastapi import APIRouter, HTTPException, Query, Request
from psycopg import AsyncConnection
from psycopg.rows import DictRow
from pydantic import BaseModel, Field
from starlette.responses import StreamingResponse

from balagh.core.config import Settings
from balagh.processing.adapters import AdapterError, check_response, storage_headers
from balagh.processing.jobs import IMAGE_LIMIT
from balagh.processing.runtime import service_url
from balagh.report_lifecycle import audit_report
from balagh.staff.auth import Actor, Staff

router = APIRouter(prefix="/staff/reports")

# One scope used for lists and object-level checks.
REPORT_COLUMNS = """
    r.id,r.reference,r.status,r.priority,r.category_id, cat.name AS category,
    r.received_at,r.review_due_at,r.resolution_due_at,r.current_department_id,
    r.current_employee_id,r.latitude,r.longitude,
    CASE WHEN r.status IN ('SUBMITTED','UNDER_REVIEW')
         THEN coalesce(r.review_due_at<now(),false)
         WHEN r.status IN ('ACCEPTED','IN_PROGRESS','RESOLVED')
         THEN coalesce(r.resolution_due_at<now(),false) ELSE false END AS overdue
"""


def scope_args(actor: Actor) -> tuple[object, ...]:
    if actor.role == "ADMIN":
        return (actor.municipality_id,)
    if actor.role == "HEAD":
        return actor.municipality_id, actor.department_id, actor.department_id
    return actor.municipality_id, actor.id, actor.department_id


def scope(actor: Actor) -> str:
    base = "r.municipality_id=%s"
    if actor.role == "ADMIN":
        return base
    if actor.role == "HEAD":
        return (
            base
            + """ AND (r.current_department_id=%s OR (
            r.current_department_id IS NULL AND r.status IN ('SUBMITTED','UNDER_REVIEW')
            AND EXISTS(SELECT FROM category_department_mappings map
                 JOIN departments d ON d.id=map.department_id AND d.is_active
                 WHERE map.municipality_id=r.municipality_id
                 AND map.category_id=r.category_id AND map.department_id=%s)))"""
        )
    return base + " AND r.current_employee_id=%s AND r.current_department_id=%s"


async def authorized_report(
    connection: AsyncConnection[DictRow], actor: Actor, report_id: UUID, *, lock: bool = False
) -> DictRow:
    row = await (
        await connection.execute(
            f"SELECT r.* FROM reports r WHERE r.id=%s AND {scope(actor)}"
            + (" FOR UPDATE OF r" if lock else ""),
            (report_id, *scope_args(actor)),
        )
    ).fetchone()
    if row is None:
        raise HTTPException(404, "Report unavailable")
    return row


@router.get("/export", name="queue_export")
@router.get("")
async def report_queue(
    request: Request,
    service: Staff,
    offset: int = Query(0, ge=0, le=10000),
    q: str = Query("", max_length=80),
    state: str = Query("", max_length=32),
    view: Literal[
        "all", "open", "overdue", "critical", "verification", "unassigned", "priority_review"
    ] = "all",
    order: Literal["new", "old"] = "new",
    start: date | None = None,
    end: date | None = None,
    department: UUID | None = None,
    category: UUID | None = None,
) -> list[DictRow]:
    async with service.database.transaction() as connection:
        actor = await service.actor(request, connection)
        if start and end and start > end:
            raise HTTPException(422, "Invalid date range")
        if view == "priority_review" and actor.role == "EMPLOYEE":
            raise HTTPException(403)
        condition = {
            "priority_review": "suggested_priority IS NOT NULL",
            "all": "true",
            "open": "status NOT IN ('CLOSED','REJECTED')",
            "overdue": "overdue",
            "critical": "priority='CRITICAL' AND status NOT IN ('CLOSED','REJECTED')",
            "verification": "status='RESOLVED'",
            "unassigned": "status='ACCEPTED' AND current_employee_id IS NULL",
        }[view]
        direction = "DESC" if order == "new" else "ASC"
        exporting = request.scope["route"].name == "queue_export"
        fields = "reference,status,category,priority,received_at,overdue" if exporting else "*"
        # Only the latest analysis may raise a review flag. Avoid a separate
        # per-report request and never replace the official priority in exports.
        suggestion = ""
        if actor.role != "EMPLOYEE" and (not exporting or view == "priority_review"):
            suggestion = """, CASE WHEN r.status NOT IN ('CLOSED','REJECTED') THEN
                (SELECT s.value FROM ai_suggestions s
                 WHERE s.report_id=r.id AND s.municipality_id=r.municipality_id
                 AND s.analysis_id=(SELECT a.id FROM ai_analyses a
                     WHERE a.report_id=r.id AND a.municipality_id=r.municipality_id
                     ORDER BY a.analysis_version DESC LIMIT 1)
                 AND s.suggestion_type='PRIORITY' AND s.status='PENDING'
                 AND s.expected_value IS NOT DISTINCT FROM r.priority
                 AND s.value IS DISTINCT FROM r.priority
                 AND s.value IN ('HIGH','CRITICAL')
                 AND r.priority IS DISTINCT FROM 'CRITICAL')
                END AS suggested_priority"""
        rows = await (
            await connection.execute(
                f"""SELECT {fields} FROM (SELECT {REPORT_COLUMNS}{suggestion} FROM reports r
                JOIN issue_categories cat ON cat.id=r.category_id
                WHERE {scope(actor)}) queue WHERE {condition}
                  AND (%s::date IS NULL OR received_at >=
                      (%s::date::timestamp AT TIME ZONE 'Asia/Hebron'))
                  AND (%s::date IS NULL OR received_at <
                      ((%s::date+1)::timestamp AT TIME ZONE 'Asia/Hebron'))
                  AND (%s::uuid IS NULL OR current_department_id=%s)
                  AND (%s::uuid IS NULL OR category_id=%s)
                  AND (%s='' OR status=%s)
                  AND strpos(lower(reference||' '||category),lower(%s))>0
                ORDER BY received_at {direction},id LIMIT %s OFFSET %s""",
                (
                    *scope_args(actor),
                    start,
                    start,
                    end,
                    end,
                    department,
                    department,
                    category,
                    category,
                    state,
                    state,
                    q.strip(),
                    1001 if exporting else 50,
                    0 if exporting else offset,
                ),
            )
        ).fetchall()
        if len(rows) > 1000:
            raise HTTPException(422, "Narrow the queue to 1000 reports")
        return rows


@router.get("/overview")
async def overview(request: Request, service: Staff) -> DictRow:
    async with service.database.transaction() as conn:
        actor = await service.actor(request, conn)
        row = await (
            await conn.execute(
                f"""
            WITH work AS (SELECT {REPORT_COLUMNS} FROM reports r
                JOIN issue_categories cat ON cat.id=r.category_id
                WHERE {scope(actor)} AND r.status NOT IN ('CLOSED','REJECTED'))
            SELECT count(*) AS open,count(*) FILTER(WHERE overdue) AS overdue,
             count(*) FILTER(WHERE status='RESOLVED') AS verification,
             count(*) FILTER(WHERE priority='CRITICAL') AS critical,
             count(*) FILTER(WHERE status='ACCEPTED' AND current_employee_id IS NULL) AS unassigned,
             (SELECT json_agg(a) FROM (SELECT id,reference,status,overdue,priority FROM work
               WHERE overdue OR priority='CRITICAL' OR status IN ('SUBMITTED','RESOLVED')
               ORDER BY (priority='CRITICAL') DESC NULLS LAST,overdue DESC,received_at
                  LIMIT 12)a) AS alerts
            FROM work""",
                scope_args(actor),
            )
        ).fetchone()
        assert row
        return row


class Note(BaseModel):
    body: str = Field(min_length=1, max_length=1500, pattern=r"^[^\x00]+$")


@router.post("/{report_id}/notes", status_code=204)
async def note(report_id: UUID, body: Note, request: Request, service: Staff) -> None:
    async with service.database.transaction() as conn:
        actor = await service.actor(request, conn, write=True)
        report = await authorized_report(conn, actor, report_id, lock=True)
        if not body.body.strip():
            raise HTTPException(422, "Empty note")
        await conn.execute(
            """INSERT INTO report_internal_notes
            (municipality_id,report_id,author_id,body) VALUES(%s,%s,%s,%s)""",
            (actor.municipality_id, report_id, actor.id, body.body.strip()),
        )
        await audit_report(conn, report, "NOTE_ADDED", actor.id, {})


@router.get("/{report_id}")
async def report_detail(report_id: UUID, request: Request, service: Staff) -> DictRow:
    async with service.database.transaction() as connection:
        actor = await service.actor(request, connection)
        report = await authorized_report(connection, actor, report_id)
        fields = (
            "id",
            "reference",
            "description",
            "input_method",
            "status",
            "priority",
            "category_id",
            "location_text",
            "area",
            "latitude",
            "longitude",
            "location_confidence",
            "received_at",
            "current_department_id",
            "current_employee_id",
        )
        result = {field: report[field] for field in fields}
        result["assignment"] = await (
            await connection.execute(
                """SELECT d.name AS department,s.full_name AS employee FROM departments d
            LEFT JOIN staff_accounts s ON s.id=%s AND s.municipality_id=d.municipality_id
            WHERE d.id=%s AND d.municipality_id=%s""",
                (
                    report["current_employee_id"],
                    report["current_department_id"],
                    actor.municipality_id,
                ),
            )
        ).fetchone()
        result["workflow_enabled"] = request.app.state.settings.report_workflow_enabled
        category = await (
            await connection.execute(
                "SELECT name FROM issue_categories WHERE id=%s AND municipality_id=%s",
                (report["category_id"], actor.municipality_id),
            )
        ).fetchone()
        assert category is not None
        result["category"] = category["name"]
        result["attachments"] = await (
            await connection.execute(
                """
                SELECT a.id,a.media_type,a.mime_type,a.display_order,
                       i.description AS image_description
                FROM report_attachments a LEFT JOIN image_analyses i ON i.attachment_id=a.id
                WHERE a.report_id=%s AND a.municipality_id=%s ORDER BY a.display_order,a.id
                """,
                (report_id, actor.municipality_id),
            )
        ).fetchall()
        result["history"] = await (
            await connection.execute(
                """
                SELECT previous_status,new_status,created_at,reason FROM report_status_history
                WHERE report_id=%s AND municipality_id=%s ORDER BY created_at DESC,id DESC
                LIMIT 100
                """,
                (report_id, actor.municipality_id),
            )
        ).fetchall()
        if result["workflow_enabled"]:
            result["review_due_at"] = report["review_due_at"]
            result["resolution_due_at"] = report["resolution_due_at"]
            result["assignments"] = await (
                await connection.execute(
                    """SELECT a.created_at,d.name AS department,s.full_name AS employee,
                    actor.full_name AS assigned_by
                FROM report_assignments a
                JOIN staff_accounts actor ON actor.municipality_id=a.municipality_id
                    AND actor.id=a.assigned_by
                LEFT JOIN departments d ON d.municipality_id=a.municipality_id
                    AND d.id=a.new_department_id
                LEFT JOIN staff_accounts s ON s.municipality_id=a.municipality_id
                    AND s.id=a.new_employee_id
                WHERE a.report_id=%s AND a.municipality_id=%s
                ORDER BY a.created_at DESC,a.id DESC LIMIT 100""",
                    (report_id, actor.municipality_id),
                )
            ).fetchall()
        result["notes"] = await (
            await connection.execute(
                """
                SELECT body,created_at FROM report_internal_notes
                WHERE report_id=%s AND municipality_id=%s
                ORDER BY created_at DESC,id DESC LIMIT 100
                """,
                (report_id, actor.municipality_id),
            )
        ).fetchall()
        return result


media_router = APIRouter()


async def _attachment(
    report_id: UUID, attachment_id: UUID, request: Request, service: Staff
) -> DictRow:
    async with service.database.transaction() as connection:
        actor = await service.actor(request, connection)
        await authorized_report(connection, actor, report_id)
        row = await (
            await connection.execute(
                """
                SELECT storage_path,mime_type,file_size FROM report_attachments
                WHERE id=%s AND report_id=%s AND municipality_id=%s
                """,
                (attachment_id, report_id, actor.municipality_id),
            )
        ).fetchone()
    if row is None:
        raise HTTPException(404, "Attachment unavailable")
    return row


@media_router.get("/reports/{report_id}/media/{attachment_id}/url")
async def media_url(
    report_id: UUID, attachment_id: UUID, request: Request, service: Staff
) -> dict[str, str]:
    # Compatibility for an already-open tab. The URL itself conveys no authority.
    await _attachment(report_id, attachment_id, request, service)
    return {"url": f"/api/v1/reports/{report_id}/media/{attachment_id}"}


@media_router.get("/reports/{report_id}/media/{attachment_id}")
async def media_content(
    report_id: UUID, attachment_id: UUID, request: Request, service: Staff
) -> StreamingResponse:
    row = await _attachment(report_id, attachment_id, request, service)
    settings: Settings = request.app.state.settings
    base, bucket, key = settings.supabase_url, settings.private_media_bucket, settings.storage_key
    path, mime, size = row["storage_path"], row["mime_type"], row["file_size"]
    if not (
        base
        and bucket
        and key
        and 0 < size <= IMAGE_LIMIT
        and mime in {"image/jpeg", "image/png", "image/webp", "audio/ogg"}
        and re.fullmatch(r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)+", path)
    ):
        raise HTTPException(503, "Private media unavailable")
    url = f"{service_url(base).rstrip('/')}/storage/v1/object/authenticated/{bucket}/{path}"
    client: http.AsyncClient = request.app.state.http
    headers = {**storage_headers(key.get_secret_value()), "Accept-Encoding": "identity"}
    try:
        upstream = await client.send(
            client.build_request("GET", url, headers=headers), stream=True, follow_redirects=False
        )
        try:
            check_response(upstream)
            if upstream.headers.get(
                "content-encoding", "identity"
            ).lower() != "identity" or upstream.headers.get("content-length", str(size)) != str(
                size
            ):
                raise AdapterError("invalid_media_length")
        except AdapterError:
            await upstream.aclose()
            raise
    except (http.RequestError, AdapterError):
        raise HTTPException(503, "Private media unavailable") from None

    async def chunks() -> AsyncIterator[bytes]:
        remaining = int(size)
        try:
            async for chunk in upstream.aiter_raw(chunk_size=65536):
                remaining -= len(chunk)
                if remaining < 0:
                    raise RuntimeError("Invalid media length")
                yield chunk
            if remaining:
                raise RuntimeError("Incomplete media")
        except http.RequestError:
            raise RuntimeError("Media stream interrupted") from None
        finally:
            await upstream.aclose()

    return StreamingResponse(
        chunks(),
        media_type=mime,
        headers={
            "Content-Length": str(size),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
            "Cross-Origin-Resource-Policy": "same-origin",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )
