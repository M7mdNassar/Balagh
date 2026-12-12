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
async def edit_account(target: UUID, body: StaffForm, request: Request, service: Staff) -> None:
    async with service.database.transaction() as conn:
        actor = await administrator(request, service, conn, write=True)
        await department_exists(conn, actor, body.department_id)
        row = await (
            await conn.execute(
                """SELECT department_id,is_active FROM staff_accounts
               WHERE municipality_id=%s AND id=%s AND role IN ('HEAD','EMPLOYEE') FOR UPDATE""",
                (actor.municipality_id, target),
            )
        ).fetchone()
        if not row:
            raise HTTPException(404, "Account unavailable")
        if row["department_id"] != body.department_id or not body.is_active:
            active = await (
                await conn.execute(
                    """SELECT 1 FROM reports WHERE municipality_id=%s AND current_employee_id=%s
                   AND status IN ('ACCEPTED','IN_PROGRESS','RESOLVED') LIMIT 1""",
                    (actor.municipality_id, target),
                )
            ).fetchone()
            if active:
                raise HTTPException(409, "Reassign active reports before changing this account")
        await conn.execute(
            """UPDATE staff_accounts SET full_name=%s,department_id=%s,is_active=%s
               WHERE municipality_id=%s AND id=%s""",
            (body.full_name, body.department_id, body.is_active, actor.municipality_id, target),
        )
        if not body.is_active or row["department_id"] != body.department_id:
            await conn.execute(
                """UPDATE staff_sessions SET revoked_at=now() WHERE municipality_id=%s
                   AND staff_id=%s AND revoked_at IS NULL""",
                (actor.municipality_id, target),
            )
        await audit(conn, actor, "STAFF_UPDATED", "STAFF_ACCOUNT", target)
