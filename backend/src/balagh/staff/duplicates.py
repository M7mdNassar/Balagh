"""Revalidate both reports inside the same transaction as the review."""

from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb
from pydantic import BaseModel

from balagh.duplicates import evidence, rank
from balagh.report_lifecycle import audit_report, change_status
from balagh.staff.auth import Staff
from balagh.staff.reports import authorized_report, scope, scope_args
from balagh.staff.workflow import Reason, require_enabled

router = APIRouter(prefix="/staff/reports")


class Decision(BaseModel):
    candidate: UUID
    version: int
    candidate_version: int
    action: Literal["confirm", "reject", "related"]
    reason: Reason


@router.get("/{target}/duplicates")
async def suggestions(target: UUID, request: Request, service: Staff) -> DictRow:
    require_enabled(request)
    async with service.database.transaction() as conn:
        actor = await service.actor(request, conn)
        if actor.role == "EMPLOYEE":
            raise HTTPException(403)
        report = await authorized_report(conn, actor, target)
        links = await (
            await conn.execute(
                f"""SELECT r.id,r.reference,h.relationship_type,
            h.confirmed_at,s.full_name FROM report_relationships h JOIN reports r
            ON (h.primary_report_id=%s AND r.id=h.secondary_report_id)
            OR (h.secondary_report_id=%s AND r.id=h.primary_report_id)
            JOIN staff_accounts s ON h.confirmed_by=s.id
            WHERE {scope(actor)} ORDER BY h.confirmed_at DESC LIMIT 50""",
                (target, target, *scope_args(actor)),
            )
        ).fetchall()
        choices = await rank(conn, report, actor) if report["status"] == "UNDER_REVIEW" else []
        return dict(
            version=report["version"],
            reviewable=report["status"] == "UNDER_REVIEW",
            links=links,
            candidates=choices,
        )


@router.post("/{target}/duplicates", status_code=204)
async def decide(target: UUID, body: Decision, request: Request, service: Staff) -> None:
    require_enabled(request)
    async with service.database.transaction() as conn:
        actor = await service.actor(request, conn, write=True)
        if actor.role == "EMPLOYEE":
            raise HTTPException(403)
        if target == body.candidate:
            raise HTTPException(409)
        pair = {
            i: await authorized_report(conn, actor, i, lock=True)
            for i in sorted((target, body.candidate))
        }
        report = pair[target]
        if (
            report["status"] != "UNDER_REVIEW"
            or report["version"] != body.version
            or pair[body.candidate]["version"] != body.candidate_version
        ):
            raise HTTPException(409)
        rows = await rank(conn, report, actor)
        match = next((r for r in rows if r["id"] == body.candidate), None)
        if not match:
            raise HTTPException(409)
        tenant = actor.municipality_id
        snapshot = dict(evidence(match), reason=body.reason, candidate=str(body.candidate))
        if body.action == "reject":
            await conn.execute(
                """INSERT INTO ai_suggestion_decisions
                (municipality_id,report_id,dismissed_report_id,decision,staff_id,reason)
                VALUES(%s,%s,%s,'DISMISSED',%s,%s)""",
                (tenant, target, body.candidate, actor.id, body.reason),
            )
        else:
            if (
                body.action == "confirm"
                and await (
                    await conn.execute(
                        """
                SELECT 1 FROM report_relationships WHERE municipality_id=%s
                AND relationship_type='DUPLICATE_OF' AND (primary_report_id=%s
                OR secondary_report_id=ANY(%s)) LIMIT 1""",
                        (tenant, target, [target, body.candidate]),
                    )
                ).fetchone()
            ):
                raise HTTPException(409)
            await conn.execute(
                """INSERT INTO report_relationships(municipality_id,
                primary_report_id,secondary_report_id,relationship_type,confirmed_by,evidence)
                VALUES(%s,%s,%s,%s,%s,%s)""",
                (
                    tenant,
                    body.candidate,
                    target,
                    "DUPLICATE_OF" if body.action == "confirm" else "RELATED_TO",
                    actor.id,
                    Jsonb(snapshot),
                ),
            )
        await audit_report(conn, report, "DUPLICATE_" + body.action.upper(), actor.id, snapshot)
        if body.action == "confirm":
            await change_status(
                conn,
                report,
                "CLOSED",
                action="DUPLICATE_LINKED",
                actor=actor.id,
                reason=body.reason,
                fields={"closed_at": datetime.now(UTC), "closure_type": "DUPLICATE_LINKED"},
            )
