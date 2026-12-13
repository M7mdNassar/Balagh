"""Staff-only extractive search and explicit publication of reviewed editions."""

from datetime import date
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from balagh.knowledge.publication import PUBLICATION_FILTER, REGISTRY_KEY
from balagh.knowledge.search import PUBLICATION_JOIN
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
             (staff_id,municipality_id,department_id,admin,request_id,question)
             VALUES (%s,%s,%s,%s,%s,%s)
             ON CONFLICT(staff_id) DO UPDATE SET question=excluded.question,
             request_id=excluded.request_id,department_id=excluded.department_id,
             admin=excluded.admin,expires_at=excluded.expires_at,due_at=now(),
             matches=NULL,token=NULL,attempts=0""",
            (
                actor.id,
                actor.municipality_id,
                actor.department_id,
                actor.role == "ADMIN",
                query,
                body.question,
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
                """SELECT matches,
            attempts>=3 AND due_at<=now() AS failed FROM staff_searches
            WHERE request_id=%s AND municipality_id=%s AND staff_id=%s
            AND admin=%s AND department_id IS NOT DISTINCT FROM %s AND expires_at>now()""",
                (
                    query,
                    actor.municipality_id,
                    actor.id,
                    actor.role == "ADMIN",
                    actor.department_id,
                ),
            )
        ).fetchone()
        if not job:
            raise HTTPException(404)
        if job["matches"] is None:
            return {"state": "FAILED" if job["failed"] else "PENDING", "hits": []}
        rows = await (
            await conn.execute(
                f"""
          SELECT d.id,c.ordinal,c.content,d.content_hash,
          coalesce(m.entry->>'title',e.title||' v'||e.number) AS title,d.visibility
          FROM knowledge_documents d JOIN knowledge_chunks c
          ON (d.municipality_id,d.id)=(c.municipality_id,c.document_id)
          {PUBLICATION_JOIN}
          JOIN staff_searches s ON s.request_id=%(query)s AND s.staff_id=%(actor)s
            AND s.expires_at>now()
          JOIN LATERAL jsonb_array_elements(s.matches) WITH ORDINALITY hit(item,pos)
            ON d.id=(hit.item->>'doc')::uuid AND c.ordinal=(hit.item->>'ordinal')::int
          WHERE d.municipality_id=%(tenant)s AND d.active AND d.approved_at<=now()
          AND ((d.visibility='PUBLIC' AND ({PUBLICATION_FILTER}))
            OR (d.visibility='INTERNAL' AND e.visibility='INTERNAL' AND e.state='ACTIVE'
              AND (e.valid_until IS NULL OR e.valid_until>(now() AT TIME ZONE 'Asia/Hebron')::date)
              AND (%(admin)s OR e.department_id=%(department)s)))
          ORDER BY hit.pos
              LIMIT 8""",
                dict(
                    query=query,
                    actor=actor.id,
                    registry=REGISTRY_KEY,
                    tenant=actor.municipality_id,
                    admin=actor.role == "ADMIN",
                    department=actor.department_id,
                ),
            )
        ).fetchall()
        return {"state": "READY", "hits": rows}


@router.get("")
async def catalog(request: Request, service: Staff) -> list[dict[str, object]]:
    async with service.database.transaction() as conn:
        actor = await administrator(request, service, conn)
        return await (
            await conn.execute(
                """SELECT id,title,visibility,department_id,
            number,state,valid_until,series FROM knowledge_editions WHERE municipality_id=%s
            AND state<>'ARCHIVED' ORDER BY due_at DESC,id LIMIT 100""",
                (actor.municipality_id,),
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
        if body.previous:
            await conn.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", ("library:" + str(tenant),)
            )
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
