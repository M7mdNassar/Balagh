import re
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import httpx2 as http
from fastapi import APIRouter, HTTPException, Query, Request
from psycopg import AsyncConnection
from psycopg.rows import DictRow
from pydantic import ValidationError

from balagh.core.config import Settings
from balagh.processing.adapters import AdapterError, check_response
from balagh.processing.runtime import service_url
from balagh.staff.auth import Actor, Staff

router = APIRouter(prefix="/staff/reports")

# One scope used for lists and object-level checks.
REPORT_SCOPE = """
    r.municipality_id=%s AND (
        %s='ADMIN' OR (%s='HEAD' AND r.current_department_id=%s)
        OR (%s='EMPLOYEE' AND r.current_employee_id=%s AND r.current_department_id=%s)
    )
"""
REPORT_COLUMNS = """
    r.id,r.reference,r.status,r.priority,r.category_id, cat.name AS category,
    r.received_at,r.review_due_at,r.resolution_due_at,r.current_department_id,
    r.current_employee_id,
    CASE WHEN r.status IN ('SUBMITTED','UNDER_REVIEW')
         THEN coalesce(r.review_due_at<now(),false)
         WHEN r.status IN ('ACCEPTED','IN_PROGRESS','RESOLVED')
         THEN coalesce(r.resolution_due_at<now(),false) ELSE false END AS overdue
"""


def scope_args(actor: Actor) -> tuple[object, ...]:
    return (
        actor.municipality_id,
        actor.role,
        actor.role,
        actor.department_id,
        actor.role,
        actor.id,
        actor.department_id,
    )


async def authorized_report(
    connection: AsyncConnection[DictRow], actor: Actor, report_id: UUID, *, lock: bool = False
) -> DictRow:
    row = await (
        await connection.execute(
            f"SELECT r.* FROM reports r WHERE r.id=%s AND {REPORT_SCOPE}"
            + (" FOR UPDATE OF r" if lock else ""),
            (report_id, *scope_args(actor)),
        )
    ).fetchone()
    if row is None:
        raise HTTPException(404, "Report unavailable")
    return row


@router.get("")
async def report_queue(
    request: Request, service: Staff, offset: int = Query(0, ge=0, le=10000)
) -> list[DictRow]:
    async with service.database.transaction() as connection:
        actor = await service.actor(request, connection)
        return await (
            await connection.execute(
                f"""SELECT {REPORT_COLUMNS} FROM reports r
                JOIN issue_categories cat ON cat.id=r.category_id
                WHERE {REPORT_SCOPE} ORDER BY r.received_at DESC, r.id LIMIT 50 OFFSET %s""",
                (*scope_args(actor), offset),
            )
        ).fetchall()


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
                SELECT a.id,a.media_type,a.mime_type,i.description AS image_description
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


async def sign_attachment(settings: Settings, client: http.AsyncClient, path: str) -> str:
    base, bucket, key = (
        settings.supabase_url,
        settings.private_media_bucket,
        settings.supabase_service_role_key,
    )
    if not base or not bucket or not key:
        raise HTTPException(503, "Private media unavailable")
    if not re.fullmatch(r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)+", path):
        raise HTTPException(503, "Private media unavailable")
    endpoint = service_url(base).rstrip("/") + "/storage/v1"
    signature_path = f"/object/sign/{bucket}/{path}"
    try:
        response = await client.post(
            endpoint + signature_path,
            headers={
                "Authorization": f"Bearer {key.get_secret_value()}",
                "apikey": key.get_secret_value(),
            },
            json={"expiresIn": 60},
        )
        check_response(response)
        signed = urlsplit(response.json()["signedURL"])
        token = parse_qs(signed.query)
        if (
            signed.scheme
            or signed.netloc
            or signed.fragment
            or signed.path != signature_path
            or token.keys() != {"token"}
            or len(token["token"]) != 1
            or not re.fullmatch(r"[A-Za-z0-9_.-]+", token["token"][0])
        ):
            raise ValueError
        return f"{endpoint}{signed.path}?{signed.query}"
    except (http.RequestError, AdapterError, KeyError, ValueError, TypeError, ValidationError):
        raise HTTPException(503, "Private media unavailable") from None


media_router = APIRouter()


@media_router.get("/reports/{report_id}/media/{attachment_id}/url")
async def media_url(
    report_id: UUID, attachment_id: UUID, request: Request, service: Staff
) -> dict[str, str]:
    async with service.database.transaction() as connection:
        actor = await service.actor(request, connection)
        await authorized_report(connection, actor, report_id)
        row = await (
            await connection.execute(
                """
                SELECT storage_path FROM report_attachments
                WHERE id=%s AND report_id=%s AND municipality_id=%s
                """,
                (attachment_id, report_id, actor.municipality_id),
            )
        ).fetchone()
    if row is None:
        raise HTTPException(404, "Attachment unavailable")
    return {
        "url": await sign_attachment(
            request.app.state.settings, request.app.state.http, row["storage_path"]
        )
    }
