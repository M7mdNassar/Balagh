"""Authorized municipal transitions and employee assignments."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal, get_args
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request
from psycopg import AsyncConnection
from psycopg.rows import DictRow
from pydantic import BaseModel, Field, StringConstraints

from balagh.analysis.contracts import Priority
from balagh.citizen import reopenable
from balagh.processing.adapters import AdapterError, SupabaseStorage, image_media
from balagh.processing.jobs import IMAGE_LIMIT
from balagh.processing.runtime import service_url
from balagh.report_lifecycle import audit_report, change_status, information_fields
from balagh.staff.auth import Actor, Staff
from balagh.staff.reports import authorized_report

router = APIRouter(prefix="/staff/reports")
Action = Literal[
    "review",
    "ask_information",
    "accept",
    "reject",
    "start_work",
    "resolve",
    "verify",
    "return_to_work",
    "reopen_rejected",
    "reopen_closed",
    "administrative_close",
]
Reason = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=600, pattern=r"^[^\x00]*$"),
]
REQUIRED_REASON = {
    "ask_information",
    "reject",
    "resolve",
    "verify",
    "return_to_work",
    "reopen_rejected",
    "reopen_closed",
    "administrative_close",
}
SOURCES = {
    "review": {"SUBMITTED"},
    "ask_information": {
        "SUBMITTED",
        "UNDER_REVIEW",
        "NEEDS_INFORMATION",
        "ACCEPTED",
        "IN_PROGRESS",
    },
    "accept": {"UNDER_REVIEW"},
    "reject": {"UNDER_REVIEW"},
    "start_work": {"ACCEPTED"},
    "resolve": {"IN_PROGRESS"},
    "verify": {"RESOLVED"},
    "return_to_work": {"RESOLVED"},
    "reopen_rejected": {"REJECTED"},
    "reopen_closed": {"CLOSED"},
    "administrative_close": {
        "SUBMITTED",
        "NEEDS_INFORMATION",
        "UNDER_REVIEW",
        "ACCEPTED",
        "IN_PROGRESS",
        "RESOLVED",
    },
}
DESTINATIONS = {
    "review": "UNDER_REVIEW",
    "ask_information": "NEEDS_INFORMATION",
    "accept": "ACCEPTED",
    "reject": "REJECTED",
    "start_work": "IN_PROGRESS",
    "resolve": "RESOLVED",
    "verify": "CLOSED",
    "return_to_work": "IN_PROGRESS",
    "reopen_rejected": "UNDER_REVIEW",
    "reopen_closed": "IN_PROGRESS",
    "administrative_close": "CLOSED",
}


class TransitionInput(BaseModel):
    action: Action
    version: int = Field(gt=0)
    reason: Reason | None = None
    department_id: UUID | None = None
    public_summary: Reason | None = None
    replacement_id: UUID | None = None


class PriorityInput(BaseModel):
    version: int = Field(gt=0)
    priority: Priority
    reason: Reason


class AssignmentInput(BaseModel):
    version: int = Field(gt=0)
    employee_id: UUID
    reason: Reason | None = None


def require_enabled(request: Request) -> None:
    if not request.app.state.settings.report_workflow_enabled:
        raise HTTPException(404, "Report workflow unavailable")


def staff_can(actor: Actor, action: Action) -> bool:
    if action in {"administrative_close", "reopen_rejected"}:
        return actor.role == "ADMIN"
    return actor.role != "EMPLOYEE" or action in {"start_work", "resolve", "ask_information"}


def can_assign(actor: Actor, report: DictRow) -> bool:
    return actor.role != "EMPLOYEE" and (
        report["status"] in {"ACCEPTED", "IN_PROGRESS"}
        or (report["status"] == "NEEDS_INFORMATION" and report["current_employee_id"] is not None)
    )


def can_transition(report: DictRow, action: Action) -> bool:
    if report.get("closure_type") == "DUPLICATE_LINKED":
        return False
    if report["status"] not in SOURCES[action]:
        return False
    if action == "accept":
        return report["location_confidence"] in {"APPROXIMATE", "EXACT"}
    if action == "ask_information":
        if report["status"] == "NEEDS_INFORMATION":
            return report["information_due_at"] is None
        if report["status"] in {"ACCEPTED", "IN_PROGRESS"}:
            return report["current_employee_id"] is not None
    return True


async def mapped_departments(
    connection: AsyncConnection[DictRow], actor: Actor, report: DictRow
) -> list[DictRow]:
    return await (
        await connection.execute(
            """
        SELECT d.id,d.name FROM category_department_mappings map JOIN departments d
            ON (d.municipality_id,d.id) = (map.municipality_id,map.department_id)
        WHERE map.municipality_id=%s AND map.category_id=%s AND d.is_active
          AND (%s='ADMIN' OR d.id=%s) ORDER BY d.name,d.id
        """,
            (actor.municipality_id, report["category_id"], actor.role, actor.department_id),
        )
    ).fetchall()


@router.get("/{report_id}/workflow")
async def workflow_options(report_id: UUID, request: Request, service: Staff) -> DictRow:
    require_enabled(request)
    async with service.database.transaction() as connection:
        actor = await service.actor(request, connection)
        report = await authorized_report(connection, actor, report_id)
        actions = [
            action
            for action in get_args(Action)
            if (staff_can(actor, action) and can_transition(report, action))
        ]
        if not report["current_employee_id"]:
            actions = [
                action for action in actions if action not in {"start_work", "reopen_closed"}
            ]
        departments = (
            await mapped_departments(connection, actor, report) if "accept" in actions else []
        )
        employees = []
        assignable = can_assign(actor, report)
        reopening = actor.role != "EMPLOYEE" and ("reopen_closed" in actions or reopenable(report))
        if assignable or reopening:
            employees = await (
                await connection.execute(
                    """SELECT id,full_name FROM staff_accounts WHERE municipality_id=%s
                   AND department_id=%s AND role='EMPLOYEE' AND is_active ORDER BY full_name,id""",
                    (actor.municipality_id, report["current_department_id"]),
                )
            ).fetchall()
        lifecycle = request.app.state.settings.citizen_lifecycle_enabled
        pending = None
        if lifecycle and actor.role != "EMPLOYEE" and reopenable(report):
            pending = await (
                await connection.execute(
                    """SELECT id,reason FROM report_reopen_requests WHERE municipality_id=%s
                   AND report_id=%s AND decision IS NULL""",
                    (actor.municipality_id, report_id),
                )
            ).fetchone()
        return {
            "version": report["version"],
            "priority": report["priority"],
            "can_set_priority": actor.role in {"HEAD", "ADMIN"}
            and report["status"] not in {"CLOSED", "REJECTED"},
            "citizen_lifecycle": lifecycle,
            "pending_reopen": pending,
            "can_add_evidence": lifecycle and report["status"] == "IN_PROGRESS",
            # A pending citizen request must have an explicit decision first.
            "actions": [] if pending else actions,
            "departments": departments,
            "employees": employees if assignable else [],
            "replacements": (
                employees
                if reopening
                and not any(e["id"] == report["current_employee_id"] for e in employees)
                else None
            ),
        }


@router.post("/{report_id}/priority")
async def set_priority(
    report_id: UUID, body: PriorityInput, request: Request, service: Staff
) -> dict[str, int]:
    """A manual assessment is independent of any AI suggestion or analysis run."""
    require_enabled(request)
    async with service.database.transaction() as connection:
        actor = await service.actor(request, connection, write=True)
        if actor.role not in {"HEAD", "ADMIN"}:
            raise HTTPException(403, "Priority change denied")
        report = await authorized_report(connection, actor, report_id, lock=True)
        if report["version"] != body.version or report["status"] in {"CLOSED", "REJECTED"}:
            raise HTTPException(409, "Report changed or priority unavailable")
        if report["priority"] == body.priority:
            return {"version": body.version}
        await connection.execute(
            "UPDATE reports SET priority=%s,version=version+1 WHERE id=%s AND municipality_id=%s",
            (body.priority, report_id, actor.municipality_id),
        )
        await audit_report(
            connection,
            report,
            "PRIORITY_CHANGED",
            actor.id,
            {
                "previous_value": report["priority"],
                "new_value": body.priority,
                "reason": body.reason,
            },
        )
        return {"version": body.version + 1}


@router.post("/{report_id}/transitions")
async def transition(
    report_id: UUID, body: TransitionInput, request: Request, service: Staff
) -> dict[str, int]:
    require_enabled(request)
    async with service.database.transaction() as connection:
        actor = await service.actor(request, connection, write=True)
        report = await authorized_report(connection, actor, report_id, lock=True)
        action = body.action
        if not staff_can(actor, action):
            raise HTTPException(403, "Transition denied")
        if report["version"] != body.version or not can_transition(report, action):
            raise HTTPException(409, "Report changed or transition unavailable")
        if request.app.state.settings.citizen_lifecycle_enabled and reopenable(report):
            # Submission takes the same report lock. A stale form cannot silently
            # decline a request or close a report awaiting a decision.
            pending = await (
                await connection.execute(
                    """SELECT 1 FROM report_reopen_requests WHERE municipality_id=%s
                    AND report_id=%s AND decision IS NULL""",
                    (actor.municipality_id, report_id),
                )
            ).fetchone()
            if pending:
                raise HTTPException(409, "Decide the pending reopening request first")
        if action in REQUIRED_REASON and not body.reason:
            raise HTTPException(422, "The selected action requires a reason")
        if action in {"start_work", "reopen_closed"} and not report["current_employee_id"]:
            raise HTTPException(409, "An employee must be assigned first")
        fields: dict[str, object] = {}
        now = datetime.now(UTC)
        if action == "reopen_closed":
            fields.update(
                await reopening_assignment(
                    connection, actor, report, body.replacement_id, body.reason
                )
            )
        if action == "accept":
            departments = await mapped_departments(connection, actor, report)
            if body.department_id is None or not any(
                d["id"] == body.department_id for d in departments
            ):
                raise HTTPException(422, "Select a responsible department for this category")
            category = await (
                await connection.execute(
                    "SELECT resolution_target_hours FROM issue_categories "
                    "WHERE municipality_id=%s AND id=%s",
                    (actor.municipality_id, report["category_id"]),
                )
            ).fetchone()
            assert category is not None
            fields.update(
                current_department_id=body.department_id,
                accepted_at=now,
                resolution_due_at=now + timedelta(hours=category["resolution_target_hours"]),
            )
            await record_assignment(
                connection, actor, report, body.department_id, None, body.reason
            )
        elif action == "ask_information":
            fields = await information_fields(connection, actor.municipality_id, body.reason)
            if report["status"] == "NEEDS_INFORMATION":
                fields["information_requested_at"] = report["received_at"]
        elif action == "resolve":
            evidence = await (
                await connection.execute(
                    "SELECT requires_evidence FROM issue_categories "
                    "WHERE municipality_id=%s AND id=%s",
                    (actor.municipality_id, report["category_id"]),
                )
            ).fetchone()
            if evidence and evidence["requires_evidence"]:
                attachments = await (
                    await connection.execute(
                        """SELECT count(*) AS count FROM report_attachments WHERE municipality_id=%s
                       AND report_id=%s AND media_type='EVIDENCE' AND display_order IN (1,2)""",
                        (actor.municipality_id, report_id),
                    )
                ).fetchone()
                if not attachments or attachments["count"] != 2:
                    raise HTTPException(409, "Before and after evidence is required")
            fields["resolved_at"] = now
        elif action in {"verify", "administrative_close"}:
            fields.update(
                closed_at=now,
                closure_type="VERIFIED" if action == "verify" else "ADMINISTRATIVE",
                information_due_at=None,
            )
        elif action in {"return_to_work", "reopen_closed"}:
            fields.update(
                closed_at=None, closure_type=None, resolved_at=None, information_due_at=None
            )
        if request.app.state.settings.citizen_lifecycle_enabled:
            if action == "reject":
                # Use only the explicitly citizen-facing message, never history notes.
                fields["public_resolution"] = body.reason
            elif action == "reopen_rejected":
                fields["public_resolution"] = None
            elif action == "verify":
                if not body.public_summary:
                    raise HTTPException(422, "A citizen-facing summary is required")
                fields["public_resolution"] = body.public_summary
            elif action in {"return_to_work", "reopen_closed", "administrative_close"}:
                fields["public_resolution"] = None
        if action == "accept":
            fields["current_employee_id"] = None
        version = await change_status(
            connection,
            report,
            DESTINATIONS[action],
            action=(
                "INFORMATION_REQUESTED"
                if DESTINATIONS[action] == report["status"]
                else "STATUS_CHANGED"
            ),
            actor=actor.id,
            reason=body.reason,
            fields=fields,
            citizen_reason=body.reason if action in {"ask_information", "reject"} else None,
        )
        return {"version": version}


async def record_assignment(
    connection: AsyncConnection[DictRow],
    actor: Actor,
    report: DictRow,
    department_id: UUID,
    employee_id: UUID | None,
    reason: str | None,
) -> None:
    await connection.execute(
        """INSERT INTO report_assignments (municipality_id,report_id,previous_department_id,
                  new_department_id,previous_employee_id,new_employee_id,assigned_by,reason)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
        (
            actor.municipality_id,
            report["id"],
            report["current_department_id"],
            department_id,
            report["current_employee_id"],
            employee_id,
            actor.id,
            reason,
        ),
    )
    await audit_report(
        connection,
        report,
        "ASSIGNMENT_CHANGED",
        actor.id,
        {
            "department_id": str(department_id),
            "employee_id": str(employee_id) if employee_id else None,
        },
    )


@router.post("/{report_id}/assignments")
async def assign(
    report_id: UUID, body: AssignmentInput, request: Request, service: Staff
) -> dict[str, int]:
    require_enabled(request)
    async with service.database.transaction() as connection:
        actor = await service.actor(request, connection, write=True)
        report = await authorized_report(connection, actor, report_id, lock=True)
        if actor.role == "EMPLOYEE":
            raise HTTPException(403, "Assignment denied")
        if report["version"] != body.version or not can_assign(actor, report):
            raise HTTPException(409, "Report changed or assignment unavailable")
        department = report["current_department_id"]
        employee = await (
            await connection.execute(
                """SELECT id FROM staff_accounts WHERE municipality_id=%s AND id=%s
                   AND department_id=%s AND role='EMPLOYEE' AND is_active FOR SHARE""",
                (actor.municipality_id, body.employee_id, department),
            )
        ).fetchone()
        if employee is None:
            raise HTTPException(422, "Select an active employee in the responsible department")
        if report["current_employee_id"] == body.employee_id:
            return {"version": body.version}
        if report["current_employee_id"] and not body.reason:
            raise HTTPException(422, "Reassignment requires a reason")
        await connection.execute(
            """UPDATE reports SET current_employee_id=%s,version=version+1
               WHERE municipality_id=%s AND id=%s""",
            (body.employee_id, actor.municipality_id, report_id),
        )
        await record_assignment(
            connection, actor, report, department, body.employee_id, body.reason
        )
        return {"version": body.version + 1}


async def reopening_assignment(
    conn: AsyncConnection[DictRow],
    actor: Actor,
    report: DictRow,
    replacement: UUID | None,
    reason: str | None,
) -> dict[str, UUID]:
    department = report["current_department_id"]
    employee = replacement or report["current_employee_id"]
    eligible = await (
        await conn.execute(
            """SELECT id FROM staff_accounts WHERE municipality_id=%s AND id=%s
            AND department_id=%s AND role='EMPLOYEE' AND is_active FOR SHARE""",
            (actor.municipality_id, employee, department),
        )
    ).fetchone()
    if not eligible:
        raise HTTPException(409, "Select an active employee before reopening")
    if employee == report["current_employee_id"]:
        return {}
    if not reason:
        raise HTTPException(422, "Reassignment requires a reason")
    await record_assignment(conn, actor, report, department, employee, reason)
    return {"current_employee_id": employee}


class ReopenDecision(BaseModel):
    version: int = Field(gt=0)
    approve: bool
    replacement_id: UUID | None = None
    reason: Reason


@router.post("/{report_id}/reopen/{request_id}")
async def decide_reopen(
    report_id: UUID, request_id: UUID, body: ReopenDecision, request: Request, service: Staff
) -> dict[str, int]:
    require_enabled(request)
    if not request.app.state.settings.citizen_lifecycle_enabled:
        raise HTTPException(404, "Reopening unavailable")
    async with service.database.transaction() as conn:
        actor = await service.actor(request, conn, write=True)
        report = await authorized_report(conn, actor, report_id, lock=True)
        if actor.role == "EMPLOYEE":
            raise HTTPException(403, "Reopening denied")
        if not reopenable(report) or report["version"] != body.version:
            raise HTTPException(409, "Report changed or reopening unavailable")
        if body.approve and not report["current_employee_id"]:
            raise HTTPException(409, "An employee must be assigned first")
        result = await conn.execute(
            """UPDATE report_reopen_requests SET decision=%s,decided_at=now(),decided_by=%s
               WHERE municipality_id=%s AND report_id=%s AND id=%s AND decision IS NULL""",
            (
                "APPROVED" if body.approve else "DECLINED",
                actor.id,
                actor.municipality_id,
                report_id,
                request_id,
            ),
        )
        if not result.rowcount:
            raise HTTPException(409, "Reopening request unavailable")
        if body.approve:
            assignment = await reopening_assignment(
                conn, actor, report, body.replacement_id, body.reason
            )
            version = await change_status(
                conn,
                report,
                "IN_PROGRESS",
                action="REOPEN_APPROVED",
                actor=actor.id,
                reason=body.reason,
                fields={
                    **assignment,
                    "closed_at": None,
                    "closure_type": None,
                    "resolved_at": None,
                    "public_resolution": None,
                },
            )
        else:
            await audit_report(
                conn,
                report,
                "REOPEN_DECLINED",
                actor.id,
                {"request_id": str(request_id), "reason": body.reason},
            )
            version = report["version"]
        return {"version": version}


@router.post("/{report_id}/evidence/{position}", status_code=204)
async def upload_evidence(
    report_id: UUID, position: Literal["before", "after"], request: Request, service: Staff
) -> None:
    require_enabled(request)
    settings = request.app.state.settings
    if not settings.citizen_lifecycle_enabled:
        raise HTTPException(404, "Evidence upload unavailable")
    order = 1 if position == "before" else 2
    async with service.database.transaction() as conn:
        actor = await service.actor(request, conn, write=True)
        report = await authorized_report(conn, actor, report_id)
        if report["status"] != "IN_PROGRESS":
            raise HTTPException(409, "Evidence is only accepted during work")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > IMAGE_LIMIT:
            raise HTTPException(413, "Image too large")
        data.extend(chunk)
    try:
        media = await asyncio.to_thread(image_media, bytes(data))
    except AdapterError:
        raise HTTPException(422, "Select a supported image") from None
    if not (settings.supabase_url and settings.storage_key and settings.private_media_bucket):
        raise HTTPException(503, "Media service unavailable")
    storage = SupabaseStorage(
        request.app.state.http,
        service_url(settings.supabase_url),
        settings.storage_key.get_secret_value(),
        settings.private_media_bucket,
    )
    path = f"{actor.municipality_id}/evidence/{report_id}/{uuid4()}"
    async with service.database.transaction() as conn:
        await conn.execute(
            "INSERT INTO draft_upload_intents (municipality_id,storage_path) VALUES (%s,%s)",
            (actor.municipality_id, path),
        )
    try:
        await storage.put(path, media)
    except AdapterError:
        raise HTTPException(503, "Media service unavailable") from None
    async with service.database.transaction() as conn:
        actor = await service.actor(request, conn, write=True)
        report = await authorized_report(conn, actor, report_id, lock=True)
        if report["status"] != "IN_PROGRESS":
            raise HTTPException(409, "Report status changed")
        result = await conn.execute(
            """INSERT INTO report_attachments (municipality_id,report_id,storage_path,media_type,
                       mime_type,file_size,display_order) VALUES (%s,%s,%s,'EVIDENCE',%s,%s,%s)
               ON CONFLICT (report_id,media_type,display_order) DO NOTHING""",
            (actor.municipality_id, report_id, path, media.mime_type, len(data), order),
        )
        if not result.rowcount:
            raise HTTPException(409, "Evidence already added")
        await conn.execute("DELETE FROM draft_upload_intents WHERE storage_path=%s", (path,))
        await audit_report(conn, report, "EVIDENCE_ADDED", actor.id, {"position": position})
