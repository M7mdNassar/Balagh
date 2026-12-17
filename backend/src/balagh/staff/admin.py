"""Municipality-scoped administration, using existing staff authorization."""

import asyncio
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from psycopg import AsyncConnection
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, SecretStr, StringConstraints

from balagh.staff.auth import PASSWORDS, Actor, Staff, Username

router = APIRouter(prefix="/staff/admin")
Name = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=120,
        pattern=r"^[^\x00-\x1f]+$",
    ),
]


class DepartmentName(BaseModel):
    name: Name


class StaffForm(BaseModel):
    full_name: Name
    department_id: UUID
    is_active: bool = True


class EditStaff(StaffForm):
    role: Literal["HEAD", "EMPLOYEE"] | None = None


class NewStaff(StaffForm):
    username: Username
    role: Literal["HEAD", "EMPLOYEE"]
    password: SecretStr = Field(min_length=12, max_length=256)


async def administrator(
    request: Request, service: Staff, conn: AsyncConnection[DictRow], *, write: bool = False
) -> Actor:
    if not request.app.state.settings.citizen_lifecycle_enabled:
        raise HTTPException(404, "Administration unavailable")
    actor = await service.actor(request, conn, write=write)
    if actor.role != "ADMIN":
        raise HTTPException(403, "Administration denied")
    return actor


async def audit(
    conn: AsyncConnection[DictRow], actor: Actor, action: str, entity: str, target: UUID
) -> None:
    await conn.execute(
        """INSERT INTO audit_logs (municipality_id,actor_type,actor_id,action,entity_type,
               entity_id,metadata) VALUES (%s,'STAFF',%s,%s,%s,%s,%s)""",
        (actor.municipality_id, actor.id, action, entity, target, Jsonb({})),
    )


async def department_exists(conn: AsyncConnection[DictRow], actor: Actor, department: UUID) -> None:
    # Share the catalog lock with deactivation through the account write.
    await conn.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
        (f"department:{actor.municipality_id}",),
    )
    row = await (
        await conn.execute(
            "SELECT 1 FROM departments WHERE municipality_id=%s AND id=%s AND is_active",
            (actor.municipality_id, department),
        )
    ).fetchone()
    if not row:
        raise HTTPException(422, "Choose an active department")


@router.get("")
async def summary(request: Request, service: Staff) -> DictRow:
    async with service.database.transaction() as conn:
        actor = await administrator(request, service, conn)
        departments = await (
            await conn.execute(
                """SELECT id,name,is_active FROM departments WHERE municipality_id=%s
               ORDER BY name,id LIMIT 200""",
                (actor.municipality_id,),
            )
        ).fetchall()
        accounts = await (
            await conn.execute(
                """SELECT id,username,full_name,role,department_id,is_active FROM staff_accounts
               WHERE municipality_id=%s ORDER BY full_name,id LIMIT 200""",
                (actor.municipality_id,),
            )
        ).fetchall()
        return {"departments": departments, "accounts": accounts}


@router.post("/departments", status_code=201)
async def add_department(body: DepartmentName, request: Request, service: Staff) -> dict[str, UUID]:
    async with service.database.transaction() as conn:
        actor = await administrator(request, service, conn, write=True)
        await conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
            (f"department:{actor.municipality_id}",),
        )
        result = await (
            await conn.execute(
                """INSERT INTO departments (municipality_id,name) SELECT %s,%s WHERE NOT EXISTS (
                   SELECT FROM departments WHERE municipality_id=%s AND lower(name)=lower(%s)
               ) RETURNING id""",
                (actor.municipality_id, body.name, actor.municipality_id, body.name),
            )
        ).fetchone()
        if not result:
            raise HTTPException(409, "Department already exists")
        target: UUID = result["id"]
        await audit(conn, actor, "DEPARTMENT_CREATED", "DEPARTMENT", target)
        return {"id": target}


@router.post("/accounts", status_code=201)
async def add_account(body: NewStaff, request: Request, service: Staff) -> dict[str, UUID]:
    async with service.database.transaction() as conn:
        actor = await administrator(request, service, conn, write=True)
        await department_exists(conn, actor, body.department_id)
        async with service.password_slots:
            hashed = await asyncio.to_thread(PASSWORDS.hash, body.password.get_secret_value())
        result = await (
            await conn.execute(
                """INSERT INTO staff_accounts
                  (municipality_id,username,password_hash,full_name,role,
                  department_id,is_active)
               VALUES (%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (username) DO NOTHING RETURNING id""",
                (
                    actor.municipality_id,
                    body.username,
                    hashed,
                    body.full_name,
                    body.role,
                    body.department_id,
                    body.is_active,
                ),
            )
        ).fetchone()
        if not result:
            raise HTTPException(409, "Username unavailable")
        target: UUID = result["id"]
        await audit(conn, actor, "STAFF_CREATED", "STAFF_ACCOUNT", target)
        return {"id": target}


@router.patch("/accounts/{target}", status_code=204)
async def edit_account(target: UUID, body: EditStaff, request: Request, service: Staff) -> None:
    async with service.database.transaction() as conn:
        actor = await administrator(request, service, conn, write=True)
        await department_exists(conn, actor, body.department_id)
        row = await (
            await conn.execute(
                """SELECT department_id,is_active,role FROM staff_accounts
               WHERE municipality_id=%s AND id=%s AND role IN ('HEAD','EMPLOYEE') FOR UPDATE""",
                (actor.municipality_id, target),
            )
        ).fetchone()
        if not row:
            raise HTTPException(404, "Account unavailable")
        role = body.role or row["role"]
        changed = (
            role != row["role"] or row["department_id"] != body.department_id or not body.is_active
        )
        if changed:
            active = await (
                await conn.execute(
                    """SELECT 1 FROM reports WHERE municipality_id=%s AND current_employee_id=%s
                   AND status IN ('ACCEPTED','IN_PROGRESS','RESOLVED','NEEDS_INFORMATION')
                   LIMIT 1""",
                    (actor.municipality_id, target),
                )
            ).fetchone()
            if active:
                raise HTTPException(409, "Reassign active reports before changing this account")
        await conn.execute(
            """UPDATE staff_accounts SET role=%s,full_name=%s,department_id=%s,is_active=%s
               WHERE municipality_id=%s AND id=%s""",
            (
                role,
                body.full_name,
                body.department_id,
                body.is_active,
                actor.municipality_id,
                target,
            ),
        )
        if changed:
            await conn.execute(
                """UPDATE staff_sessions SET revoked_at=now() WHERE municipality_id=%s
                   AND staff_id=%s AND revoked_at IS NULL""",
                (actor.municipality_id, target),
            )
        await audit(conn, actor, "STAFF_UPDATED", "STAFF_ACCOUNT", target)


class DepartmentEdit(DepartmentName):
    is_active: bool


class Category(DepartmentEdit):
    id: UUID | None = None
    slug: str = Field(pattern=r"^[a-z][a-z0-9-]{1,59}$")
    review_target_hours: int = Field(ge=1, le=8760)
    resolution_target_hours: int = Field(ge=1, le=8760)
    requires_evidence: bool
    departments: list[UUID] = Field(min_length=1, max_length=50)


@router.get("/controls")
async def controls(request: Request, service: Staff) -> DictRow:
    async with service.database.transaction() as conn:
        a = await administrator(request, service, conn)
        scope = (a.municipality_id,)
        categories = await (
            await conn.execute(
                """SELECT c.*,
            ARRAY(SELECT department_id FROM category_department_mappings WHERE category_id=c.id)
            AS departments FROM issue_categories c WHERE municipality_id=%s ORDER BY slug""",
                scope,
            )
        ).fetchall()
        events = await (
            await conn.execute(
                """SELECT created_at,action,entity_type,actor_type FROM audit_logs
            WHERE municipality_id=%s ORDER BY created_at DESC LIMIT 30""",
                scope,
            )
        ).fetchall()
        sample = await (
            await conn.execute(
                """SELECT sampled_at,workflow,due_notifications,dead_notifications,
            pending_questions,failed_questions,failed_jobs,
            capabilities-'questions_7d' AS capabilities,
            sampled_at>now()-interval '3 minutes' AS fresh
            FROM worker_health WHERE municipality_id=%s""",
                scope,
            )
        ).fetchone()
        from balagh.analysis.service import enabled

        return {
            "categories": categories,
            "events": events,
            "worker": sample,
            "analysis": await enabled(conn, a.municipality_id),
        }


@router.patch("/departments/{target}", status_code=204)
async def update_department(
    target: UUID, body: DepartmentEdit, request: Request, service: Staff
) -> None:
    async with service.database.transaction() as conn:
        actor = await administrator(request, service, conn, write=True)
        tenant = actor.municipality_id
        await conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (f"department:{tenant}",)
        )
        if not body.is_active:
            busy = await (
                await conn.execute(
                    """SELECT FROM staff_accounts WHERE department_id=%s AND is_active
              UNION ALL SELECT FROM category_department_mappings WHERE department_id=%s
              UNION ALL SELECT FROM reports WHERE current_department_id=%s
              AND status NOT IN ('CLOSED','REJECTED') LIMIT 1""",
                    (target, target, target),
                )
            ).fetchone()
            if busy is not None:
                raise HTTPException(409, "Department still in use")
        result = await conn.execute(
            """UPDATE departments SET name=%s,is_active=%s
            WHERE municipality_id=%s AND id=%s AND NOT EXISTS(
            SELECT FROM departments WHERE municipality_id=%s AND lower(name)=lower(%s) AND
                id<>%s)""",
            (body.name, body.is_active, tenant, target, tenant, body.name, target),
        )
        if result.rowcount != 1:
            raise HTTPException(409, "Department unavailable")
        await audit(conn, actor, "DEPARTMENT_CHANGED", "DEPARTMENT", target)


@router.put("/categories", status_code=204)
async def save_category(body: Category, request: Request, service: Staff) -> None:
    async with service.database.transaction() as conn:
        actor = await administrator(request, service, conn, write=True)
        tenant = actor.municipality_id
        await conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (f"department:{tenant}",)
        )
        existing = await (
            await conn.execute(
                """SELECT id FROM issue_categories
            WHERE municipality_id=%s AND slug=%s FOR UPDATE""",
                (tenant, body.slug),
            )
        ).fetchone()
        if (existing["id"] if existing else None) != body.id:
            raise HTTPException(409, "Category identity mismatch")
        ids = list(set(body.departments))
        available = await conn.execute(
            """SELECT id FROM departments WHERE municipality_id=%s
            AND id=ANY(%s) AND is_active""",
            (tenant, ids),
        )
        if available.rowcount != len(ids):
            raise HTTPException(422, "Invalid mapping")
        row = await (
            await conn.execute(
                """INSERT INTO issue_categories
            (municipality_id,slug,name,is_active,review_target_hours,resolution_target_hours,requires_evidence)
            VALUES(%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (municipality_id,slug) DO UPDATE SET
            name=excluded.name,is_active=excluded.is_active,review_target_hours=excluded.review_target_hours,
            resolution_target_hours=excluded.resolution_target_hours,requires_evidence=excluded.requires_evidence
            RETURNING id""",
                (
                    tenant,
                    body.slug,
                    body.name,
                    body.is_active,
                    body.review_target_hours,
                    body.resolution_target_hours,
                    body.requires_evidence,
                ),
            )
        ).fetchone()
        assert row
        await conn.execute(
            "DELETE FROM category_department_mappings WHERE municipality_id=%s AND category_id=%s",
            (tenant, row["id"]),
        )
        await conn.execute(
            """INSERT INTO category_department_mappings(municipality_id,category_id,department_id)
            SELECT %s,%s,unnest(%s::uuid[])""",
            (tenant, row["id"], ids),
        )
        await audit(conn, actor, "CATEGORY_CONFIGURED", "CATEGORY", row["id"])


class Toggle(BaseModel):
    enabled: bool


@router.put("/analysis", status_code=204)
async def toggle(body: Toggle, request: Request, service: Staff) -> None:
    async with service.database.transaction() as conn:
        actor = await administrator(request, service, conn, write=True)
        settings = request.app.state.settings
        if body.enabled and not (
            settings.report_analysis_enabled and settings.report_analysis_from
        ):
            raise HTTPException(409, "Hosted analysis not configured")
        await conn.execute(
            """INSERT INTO app_config(municipality_id,key,value,category,updated_by)
            VALUES(%s,'report_analysis_enabled',%s,'AI',%s)
            ON CONFLICT(municipality_id,key) DO UPDATE SET
                value=excluded.value,updated_by=excluded.updated_by""",
            (actor.municipality_id, Jsonb(body.enabled), actor.id),
        )
        await audit(
            conn,
            actor,
            "ANALYSIS_ENABLED" if body.enabled else "ANALYSIS_DISABLED",
            "MUNICIPALITY",
            actor.municipality_id,
        )
