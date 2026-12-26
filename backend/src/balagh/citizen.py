"""Telegram-issued, owner-scoped HTTPS tracking and citizen actions."""

import secrets
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request, Response
from psycopg import AsyncConnection
from psycopg.rows import DictRow
from pydantic import BaseModel, Field, StringConstraints

from balagh.core.config import Settings
from balagh.processing.database import Database
from balagh.staff.auth import TOKEN_PATTERN, session_hash

router = APIRouter(prefix="/citizen")
COOKIE = "__Host-balagh_citizen"
AGE = 8 * 60 * 60
CitizenText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=600, pattern=r"^[^\x00]*$"),
]


class Exchange(BaseModel):
    token: str


class Feedback(BaseModel):
    rating: int = Field(ge=1, le=5)
    comment: CitizenText | None = None


class Reopen(BaseModel):
    reason: CitizenText


def database(request: Request, *, write: bool = False) -> Database:
    settings: Settings = request.app.state.settings
    if not settings.citizen_lifecycle_enabled or not settings.processing_database_url:
        raise HTTPException(404, "Tracking unavailable")
    if write:
        origins = {
            origin.strip() for origin in settings.allowed_origins.split(",") if origin.strip()
        }
        if request.headers.get("origin") not in origins:
            raise HTTPException(403, "Origin denied")
    db: Database = request.app.state.api_database
    return db


async def issue_token(
    connection: AsyncConnection[DictRow], municipality: UUID, citizen: UUID, ttl: int
) -> str:
    token = secrets.token_urlsafe(32)
    await connection.execute(
        """INSERT INTO website_login_tokens (municipality_id,citizen_id,token_hash,expires_at)
           VALUES (%s,%s,%s, now() + %s * interval '1 second')""",
        (municipality, citizen, session_hash(token), min(ttl, 300)),
    )
    return token


@router.post("/exchange", status_code=204)
async def exchange(body: Exchange, request: Request, response: Response) -> None:
    token = secrets.token_urlsafe(32)
    async with database(request, write=True).transaction() as conn:
        # Rotate the browser identity even for a consumed or malformed link.
        previous = request.cookies.get(COOKIE, "")
        if TOKEN_PATTERN.fullmatch(previous):
            await conn.execute(
                "UPDATE citizen_sessions SET revoked_at=now() WHERE session_hash=%s",
                (session_hash(previous),),
            )
        row = await (
            await conn.execute(
                """UPDATE website_login_tokens AS t SET used_at=now()
               FROM citizen_accounts c JOIN municipalities m ON m.id=c.municipality_id
               WHERE (t.municipality_id,t.citizen_id)=(c.municipality_id,c.id)
                 AND m.is_active AND NOT c.is_blocked AND t.token_hash=%s
                 AND t.used_at IS NULL AND t.expires_at>now()
               RETURNING t.municipality_id,t.citizen_id""",
                (session_hash(body.token) if TOKEN_PATTERN.fullmatch(body.token) else None,),
            )
        ).fetchone()
        if not row:
            # Raising here would roll back revocation of the previous session.
            response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="strict")
            response.status_code = 409
            return
        await conn.execute(
            """INSERT INTO citizen_sessions (municipality_id,citizen_id,session_hash,expires_at)
               VALUES (%s,%s,%s,now() + %s * interval '1 second')""",
            (row["municipality_id"], row["citizen_id"], session_hash(token), AGE),
        )
    response.set_cookie(
        COOKIE, token, secure=True, httponly=True, samesite="strict", max_age=AGE, path="/"
    )


async def identity(connection: AsyncConnection[DictRow], request: Request) -> DictRow:
    if request.headers.get("authorization"):
        from balagh.mini_auth import owner

        return await owner(connection, request)
    token = request.cookies.get(COOKIE, "")
    if not TOKEN_PATTERN.fullmatch(token):
        raise HTTPException(401, "Citizen sign-in required")
    row = await (
        await connection.execute(
            """SELECT s.municipality_id,s.citizen_id FROM citizen_sessions s
           JOIN citizen_accounts c ON (c.municipality_id,c.id)=(s.municipality_id,s.citizen_id)
           JOIN municipalities m ON m.id=s.municipality_id
           WHERE m.is_active AND NOT c.is_blocked AND s.session_hash=%s
             AND s.revoked_at IS NULL AND s.expires_at > now()""",
            (session_hash(token),),
        )
    ).fetchone()
    if not row:
        raise HTTPException(401, "Citizen sign-in required")
    return row


@router.post("/logout", status_code=204)
async def logout(request: Request, response: Response) -> None:
    async with database(request, write=True).transaction() as conn:
        token = request.cookies.get(COOKIE, "")
        if TOKEN_PATTERN.fullmatch(token):
            await conn.execute(
                "UPDATE citizen_sessions SET revoked_at=now() WHERE session_hash=%s",
                (session_hash(token),),
            )
    response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="strict")


@router.get("/reports")
async def reports(
    request: Request,
    offset: int = Query(0, ge=0, le=2147483647),
    limit: int = Query(100, ge=1, le=100),
) -> list[DictRow]:
    async with database(request).transaction() as conn:
        actor = await identity(conn, request)
        return await (
            await conn.execute(
                """SELECT r.id,r.reference,r.status,r.received_at,c.name AS category
               FROM reports r JOIN issue_categories c
               ON (r.municipality_id,r.category_id)=(c.municipality_id,c.id)
               WHERE r.municipality_id=%s AND r.citizen_id=%s
               ORDER BY r.received_at DESC,r.id LIMIT %s OFFSET %s""",
                (actor["municipality_id"], actor["citizen_id"], limit, offset),
            )
        ).fetchall()


async def owned(
    conn: AsyncConnection[DictRow], request: Request, report_id: UUID, *, lock: bool = False
) -> DictRow:
    actor = await identity(conn, request)
    row = await (
        await conn.execute(
            """SELECT id,municipality_id,citizen_id,reference,status,received_at,closure_type,
                  information_prompt,public_resolution,latitude,longitude FROM reports
           WHERE municipality_id=%s AND citizen_id=%s AND id=%s"""
            + (" FOR UPDATE" if lock else ""),
            (actor["municipality_id"], actor["citizen_id"], report_id),
        )
    ).fetchone()
    if not row:
        raise HTTPException(404, "Report unavailable")
    return row


async def current_reopen(
    conn: AsyncConnection[DictRow], scope: tuple[UUID, UUID]
) -> DictRow | None:
    return await (
        await conn.execute(
            """SELECT decision FROM report_reopen_requests
           WHERE municipality_id=%s AND report_id=%s
           AND created_at >= COALESCE((
                SELECT max(created_at) FROM report_status_history
               WHERE municipality_id=%s AND report_id=%s AND new_status='RESOLVED'),'-infinity')
           ORDER BY created_at DESC,id DESC LIMIT 1""",
            (*scope, *scope),
        )
    ).fetchone()


@router.get("/reports/{report_id}")
async def detail(
    report_id: UUID, request: Request, history_offset: int = Query(0, ge=0, le=2147483647)
) -> DictRow:
    async with database(request).transaction() as conn:
        report = await owned(conn, request, report_id)
        scope = (report["municipality_id"], report_id)
        history = await (
            await conn.execute(
                """SELECT new_status,created_at FROM report_status_history
               WHERE municipality_id=%s AND report_id=%s AND citizen_visible ORDER BY
                  created_at DESC,id DESC LIMIT 51 OFFSET %s""",
                (*scope, history_offset),
            )
        ).fetchall()
        feedback = await (
            await conn.execute(
                "SELECT rating FROM report_feedback WHERE municipality_id=%s AND report_id=%s",
                scope,
            )
        ).fetchone()
        reopen = await current_reopen(conn, scope)
        return {
            "id": report_id,
            "reference": report["reference"],
            "status": report["status"],
            "received_at": report["received_at"],
            "history": history[:50][::-1],
            "older_history": len(history) > 50,
            "latitude": report["latitude"],
            "longitude": report["longitude"],
            "information_prompt": report["information_prompt"]
            if report["status"] == "NEEDS_INFORMATION"
            else None,
            "resolution": report["public_resolution"],
            "rating": feedback["rating"] if feedback else None,
            "can_feedback": report["closure_type"] == "VERIFIED" and not feedback,
            "reopen_status": (reopen["decision"] or "PENDING") if reopen else None,
            "can_reopen": reopenable(report) and not reopen,
        }


@router.post("/reports/{report_id}/feedback", status_code=204)
async def feedback(report_id: UUID, body: Feedback, request: Request) -> None:
    async with database(request, write=True).transaction() as conn:
        report = await owned(conn, request, report_id, lock=True)
        if report["closure_type"] != "VERIFIED":
            raise HTTPException(409, "Feedback unavailable")
        result = await conn.execute(
            """INSERT INTO report_feedback (municipality_id,report_id,citizen_id,rating,comment)
               VALUES (%s,%s,%s,%s,%s) ON CONFLICT (report_id) DO NOTHING""",
            (report["municipality_id"], report_id, report["citizen_id"], body.rating, body.comment),
        )
        if not result.rowcount:
            raise HTTPException(409, "Feedback already recorded")


def reopenable(report: DictRow) -> bool:
    status = str(report["status"])
    return status == "RESOLVED" or (
        status == "CLOSED" and str(report["closure_type"]) == "VERIFIED"
    )


@router.post("/reports/{report_id}/reopen", status_code=204)
async def reopen(report_id: UUID, body: Reopen, request: Request) -> None:
    async with database(request, write=True).transaction() as conn:
        report = await owned(conn, request, report_id, lock=True)
        if not reopenable(report) or await current_reopen(
            conn, (report["municipality_id"], report_id)
        ):
            raise HTTPException(409, "Reopening unavailable")
        result = await conn.execute(
            """INSERT INTO report_reopen_requests (municipality_id,citizen_id,report_id,reason)
               VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
            (report["municipality_id"], report["citizen_id"], report_id, body.reason),
        )
        if not result.rowcount:
            raise HTTPException(409, "Request already pending")
