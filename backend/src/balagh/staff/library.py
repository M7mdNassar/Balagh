"""Staff-only grounded answers and explicit publication of reviewed editions."""

from datetime import date
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from balagh.knowledge.model import VERSION
from balagh.knowledge.search import INTERNAL_FILTER, cited_section
from balagh.staff.admin import administrator, audit, department_exists
from balagh.staff.auth import Staff

router = APIRouter(prefix="/staff/library")


class Draft(BaseModel):
    title: str = Field(min_length=1, max_length=100, pattern=r"^[^\x00-\x1f]+$")
    markdown: str = Field(min_length=1, max_length=32000)
    visibility: Literal["PUBLIC", "INTERNAL"]
    department_id: UUID | None = None
    valid_until: date | None = None
    previous: UUID | None = None


class Search(BaseModel):
    locale: Literal["ar", "en"] = "ar"
    question: str = Field(min_length=2, max_length=400)


@router.post("/search", status_code=202)
async def search(request: Request, service: Staff, body: Search) -> dict[str, UUID]:
    if not request.app.state.settings.citizen_lifecycle_enabled:
        raise HTTPException(404)
    if len(body.question.strip()) < 2 or "\x00" in body.question:
        raise HTTPException(422)
    async with service.database.transaction() as conn:
        actor = await service.actor(request, conn, write=True)
        query = uuid4()
        await conn.execute(
            """INSERT INTO staff_searches
             (staff_id,municipality_id,department_id,admin,request_id,question,staff_role,locale)
             VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
             ON CONFLICT(staff_id) DO UPDATE SET question=excluded.question,
             request_id=excluded.request_id,department_id=excluded.department_id,
             admin=excluded.admin,expires_at=excluded.expires_at,due_at=now(),
             matches=NULL,token=NULL,attempts=0,answer=NULL,
             staff_role=excluded.staff_role,locale=excluded.locale""",
            (
                actor.id,
                actor.municipality_id,
                actor.department_id,
                actor.role == "ADMIN",
                query,
                body.question,
                actor.role,
                body.locale,
            ),
        )
        await audit(conn, actor, "LIBRARY_SEARCH", "STAFF_SEARCH", query)
        return {"id": query}


@router.get("/search/{query}")
async def results(query: UUID, request: Request, service: Staff) -> dict[str, object]:
    if not request.app.state.settings.citizen_lifecycle_enabled:
        raise HTTPException(404)
    async with service.database.transaction() as conn:
        actor = await service.actor(request, conn)
        job = await (
            await conn.execute(
                """SELECT matches,answer,
            attempts>=3 AND due_at<=now() AS failed,
            NOT EXISTS (SELECT FROM worker_health h WHERE h.municipality_id=s.municipality_id
              AND h.sampled_at>now()-interval '3 minutes'
              AND h.capabilities->>'index'='true') AS delayed,
            (SELECT outcome IN ('FAILED','BLOCKED') FROM ai_executions x
              WHERE s.matches IS NOT NULL AND s.answer IS NULL
              AND x.municipality_id=s.municipality_id AND x.subject_id=s.request_id
              AND operation='employee' ORDER BY x.started_at DESC LIMIT 1) AS interrupted
            FROM staff_searches s
            WHERE request_id=%s AND municipality_id=%s AND staff_id=%s
            AND staff_role=%s AND admin=%s AND expires_at>now()
            AND department_id IS NOT DISTINCT FROM %s""",
                (
                    query,
                    actor.municipality_id,
                    actor.id,
                    actor.role,
                    actor.role == "ADMIN",
                    actor.department_id,
                ),
            )
        ).fetchone()
        if not job:
            raise HTTPException(404)
        if job["matches"] is None:
            return {
                "state": "FAILED" if job["failed"] else "PENDING",
                "hits": [],
                "delayed": job["delayed"],
            }
        rows = await (
            await conn.execute(
                f"""
          SELECT d.id,c.ordinal,c.content,d.content_hash,e.title||' v'||e.number AS title,
            d.visibility,e.operator_guidance IS NOT NULL AS guidance,hit.item->>'quote' AS quote,
            hit.item->>'section' AS section
          FROM knowledge_documents d JOIN knowledge_chunks c
          ON (d.municipality_id,d.id)=(c.municipality_id,c.document_id)
          JOIN knowledge_editions e ON e.id=d.edition_id AND e.municipality_id=d.municipality_id
          JOIN staff_searches s ON s.request_id=%(query)s AND s.staff_id=%(actor)s
            AND s.expires_at>now() AND s.municipality_id=d.municipality_id
          JOIN LATERAL jsonb_array_elements(s.matches) WITH ORDINALITY hit(item,pos)
            ON d.id=(hit.item->>'doc')::uuid AND c.ordinal=(hit.item->>'ordinal')::int
          WHERE d.municipality_id=%(tenant)s AND d.embedding_version=%(version)s
          AND ({INTERNAL_FILTER}) ORDER BY hit.pos LIMIT 8""",
                dict(
                    query=query,
                    actor=actor.id,
                    version=VERSION,
                    tenant=actor.municipality_id,
                    admin=actor.role == "ADMIN",
                    dept=actor.department_id,
                ),
            )
        ).fetchall()
        for row in rows:
            if row["quote"] and row["quote"] not in " ".join(row["content"].split()):
                row["quote"] = None
            row["section"] = cited_section(row["content"], row["quote"] or "")
        # Suppress the entire generated answer if even one source lost eligibility.
        answer = (
            job["answer"]
            if rows and len(rows) == len(job["matches"]) and all(r["quote"] for r in rows)
            else None
        )
        if job["interrupted"] and not answer:
            return {"state": "READY", "hits": rows, "answer": None, "unavailable": True}
        return {"state": "READY", "hits": rows, "answer": answer}


@router.get("")
async def catalog(
    request: Request,
    service: Staff,
    offset: int = Query(0, ge=0, le=2147483647),
    limit: int = Query(100, ge=1, le=100),
) -> list[dict[str, object]]:
    async with service.database.transaction() as conn:
        actor = await administrator(request, service, conn)
        return await (
            await conn.execute(
                """SELECT id,title,visibility,department_id,
            number,state,valid_until,series,operator_guidance IS NOT NULL AS guidance,
            attempts,CASE WHEN state='FAILED' THEN coalesce(
                (SELECT x.error_code FROM ai_executions x
                 WHERE x.municipality_id=e.municipality_id AND x.subject_id=e.id
                 AND x.operation='index' ORDER BY started_at DESC LIMIT 1),'index_interrupted')
                 END AS failure
            FROM knowledge_editions e WHERE municipality_id=%s
            AND state<>'ARCHIVED' ORDER BY due_at DESC,id LIMIT %s OFFSET %s""",
                (actor.municipality_id, limit, offset),
            )
        ).fetchall()


@router.get("/{doc}")
async def preview(doc: UUID, request: Request, service: Staff) -> dict[str, object]:
    async with service.database.transaction() as conn:
        actor = await administrator(request, service, conn)
        row = await (
            await conn.execute(
                """SELECT markdown FROM knowledge_editions
            WHERE municipality_id=%s AND id=%s""",
                (actor.municipality_id, doc),
            )
        ).fetchone()
        if not row:
            raise HTTPException(404)
        return row


@router.post("", status_code=201)
async def draft(request: Request, service: Staff, body: Draft) -> dict[str, UUID]:
    if (
        (body.visibility == "PUBLIC") != (body.department_id is None)
        or not body.title.strip()
        or (not body.markdown.strip() or "\x00" in body.markdown)
    ):
        raise HTTPException(422)
    async with service.database.transaction() as conn:
        actor = await administrator(request, service, conn, write=True)
        tenant, doc = actor.municipality_id, uuid4()
        if body.department_id:
            await department_exists(conn, actor, body.department_id)
        series, number = uuid4(), 1
        await conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", ("library:" + str(tenant),)
        )
        duplicate = await (
            await conn.execute(
                """SELECT id FROM knowledge_editions WHERE municipality_id=%s
            AND state IN ('DRAFT','QUEUED','INDEXING','ACTIVE')
            AND visibility=%s AND department_id IS NOT DISTINCT FROM %s
            AND markdown=%s AND valid_until IS NOT DISTINCT FROM %s LIMIT 1""",
                (tenant, body.visibility, body.department_id, body.markdown, body.valid_until),
            )
        ).fetchone()
        if duplicate:
            raise HTTPException(409, "Edition already exists")
        if body.previous:
            prior = await (
                await conn.execute(
                    """SELECT series,number FROM knowledge_editions e
                WHERE id=%s AND municipality_id=%s AND visibility=%s
                AND department_id IS NOT DISTINCT FROM %s AND NOT EXISTS(
                    SELECT FROM knowledge_editions v WHERE v.series=e.series
                    AND v.municipality_id=e.municipality_id AND v.number>e.number)""",
                    (body.previous, tenant, body.visibility, body.department_id),
                )
            ).fetchone()
            if not prior:
                raise HTTPException(409, "Scope or version changed")
            series, number = prior["series"], prior["number"] + 1
        await conn.execute(
            """INSERT INTO knowledge_editions(id,municipality_id,series,number,
            title,markdown,department_id,visibility,valid_until,created_by)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (
                doc,
                tenant,
                series,
                number,
                body.title,
                body.markdown,
                body.department_id,
                body.visibility,
                body.valid_until,
                actor.id,
            ),
        )
        await audit(conn, actor, "DOCUMENT_DRAFTED", "KNOWLEDGE", doc)
        return {"id": doc}


@router.post("/{doc}/{action}", status_code=204)
async def transition(
    doc: UUID,
    action: Literal["approve", "retire", "archive", "reactivate"],
    request: Request,
    service: Staff,
) -> None:
    async with service.database.transaction() as conn:
        actor = await administrator(request, service, conn, write=True)
        tenant = actor.municipality_id
        await conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", ("library:" + str(tenant),)
        )
        if action == "reactivate":
            result = await conn.execute(
                """UPDATE knowledge_editions e SET state='ACTIVE',
                approved_by=%s,approved_at=now() WHERE id=%s AND municipality_id=%s
                AND state='RETIRED' AND (valid_until IS NULL OR
                    valid_until>(now() AT TIME ZONE 'Asia/Hebron')::date)
                AND NOT EXISTS(SELECT FROM knowledge_editions v WHERE v.series=e.series
                AND v.municipality_id=e.municipality_id AND v.number>e.number)""",
                (actor.id, doc, tenant),
            )
        elif action == "approve":
            result = await conn.execute(
                """UPDATE knowledge_editions e SET state='QUEUED',
                approved_by=%s,approved_at=now(),attempts=0,due_at=now()
                WHERE id=%s AND municipality_id=%s AND state IN ('DRAFT','FAILED')
                AND (valid_until IS NULL OR valid_until>(now() AT TIME ZONE 'Asia/Hebron')::date)
                AND NOT EXISTS(SELECT FROM knowledge_editions v WHERE v.series=e.series
                AND v.municipality_id=e.municipality_id AND (v.number>e.number
                OR v.state IN ('QUEUED','INDEXING')))""",
                (actor.id, doc, tenant),
            )
        else:
            result = await conn.execute(
                """UPDATE knowledge_editions SET state=%s
                WHERE id=%s AND municipality_id=%s AND state=ANY(%s)""",
                (
                    "RETIRED" if action == "retire" else "ARCHIVED",
                    doc,
                    tenant,
                    ["ACTIVE"] if action == "retire" else ["DRAFT", "FAILED", "RETIRED"],
                ),
            )
        if result.rowcount != 1:
            raise HTTPException(409)
        await audit(conn, actor, "DOCUMENT_" + action.upper(), "KNOWLEDGE", doc)
