"""Authorized municipal transitions and employee assignments."""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal, get_args
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from psycopg import AsyncConnection
from psycopg.rows import DictRow
from pydantic import BaseModel, Field, StringConstraints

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
    "ask_information": {"SUBMITTED", "UNDER_REVIEW", "NEEDS_INFORMATION"},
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
    return actor.role != "EMPLOYEE" or action in {"start_work", "resolve"}


def can_assign(actor: Actor, report: DictRow) -> bool:
    return actor.role != "EMPLOYEE" and report["status"] in {"ACCEPTED", "IN_PROGRESS"}


def can_transition(report: DictRow, action: Action) -> bool:
    if report["status"] not in SOURCES[action]:
        return False
    if action == "ask_information" and report["status"] == "NEEDS_INFORMATION":
        return report["information_due_at"] is None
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
        if can_assign(actor, report):
            employees = await (
                await connection.execute(
                    """SELECT id,full_name FROM staff_accounts WHERE municipality_id=%s
                   AND department_id=%s AND role='EMPLOYEE' AND is_active ORDER BY full_name,id""",
                    (actor.municipality_id, report["current_department_id"]),
                )
            ).fetchall()
        return {
            "version": report["version"],
            "actions": actions,
            "departments": departments,
            "employees": employees,
        }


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
        if action in REQUIRED_REASON and not body.reason:
            raise HTTPException(422, "The selected action requires a reason")
        if action in {"start_work", "reopen_closed"} and not report["current_employee_id"]:
            raise HTTPException(409, "An employee must be assigned first")
        fields: dict[str, object] = {}
        now = datetime.now(UTC)
        if action == "accept":
            if report["location_confidence"] not in {"APPROXIMATE", "EXACT"}:
                raise HTTPException(409, "A usable location is required")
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
