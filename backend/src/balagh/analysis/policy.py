"""Extractive, local policy context. Only pointers survive the worker lease."""

import asyncio
import logging
from collections.abc import Callable
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb

from balagh.analysis.contracts import Snapshot
from balagh.knowledge.model import VERSION
from balagh.knowledge.publication import PUBLICATION_FILTER, REGISTRY_KEY
from balagh.knowledge.search import INTERNAL_FILTER, PUBLICATION_JOIN, StaffScope, retrieve
from balagh.knowledge.service import Embedder, topics
from balagh.processing.database import Database
from balagh.processing.usage import execution
from balagh.staff.auth import Actor

logger = logging.getLogger(__name__)


async def enrich(
    db: Database, snapshot: Snapshot, encoder: Callable[[], Embedder], analysis_id: UUID
) -> DictRow:
    try:
        async with asyncio.timeout(6):
            category = next(
                (c.name for c in snapshot.categories if c.id == snapshot.category_id), ""
            )
            # Include suggested labels for rerouted reports, never raw model claims.
            async with db.transaction() as conn:
                runs = await (
                    await conn.execute(
                        """
                    SELECT structured_result->'suggestions' AS items FROM ai_agent_runs
                    WHERE municipality_id=%s AND report_id=%s AND analysis_id=%s
                    AND status='SUCCEEDED' AND agent_name IN ('triage','priority')""",
                        (snapshot.municipality_id, snapshot.report_id, analysis_id),
                    )
                ).fetchall()
            labels = {str(c.id): c.name for c in snapshot.categories}
            labels.update(
                {str(k): v for c in snapshot.categories for k, v in c.departments.items()}
            )
            choices = [item for run in runs for item in run["items"]]
            suggested = " ".join(labels.get(i["value"], "")[:60] for i in choices)
            subject = f"{category[:60]} {suggested} {snapshot.description[:200]}"
            priority = next((i["value"] for i in choices if i["kind"] == "PRIORITY"), "")
            query = f"{subject} {priority} تصنيف الأولوية إجراء priority procedure"
            async with execution(db, snapshot.municipality_id, analysis_id, "policy"):
                vector = await asyncio.to_thread(lambda: encoder().encode(query, query=True))
            terms = topics(subject)
            refs = []
            for scope in (StaffScope(False, snapshot.current_department_id), None):
                rows = await retrieve(
                    db, snapshot.municipality_id, VERSION, vector, query, staff=scope
                )
                for row in rows:
                    content = row["content"]
                    if not terms.intersection(topics(content)) or not row["lexical_score"]:
                        continue
                    refs.append(
                        dict(
                            doc=str(row["document_id"]),
                            ordinal=row["ordinal"],
                            digest=row["content_hash"],
                        )
                    )
                    break
            return {"state": "MATCHED" if refs else "EMPTY", "refs": refs}
    except Exception as exc:
        logger.warning("policy_context_unavailable error=%s", type(exc).__name__)
        return {"state": "UNAVAILABLE", "refs": []}


async def resolve(
    conn: AsyncConnection[DictRow], actor: Actor, department: UUID | None, analyses: list[DictRow]
) -> None:
    # Recheck both the current assignment AND the viewer before returning a passage.
    refs: list[DictRow] = []
    for row in analyses:
        policy = row.pop("policy", None) or {}
        row["policy_state"] = policy.get("state", "SKIPPED")
        row["sources"] = []
        refs.extend(dict(ref, analysis=str(row["id"])) for ref in policy.get("refs", []))
    if not refs:
        return
    sources = await (
        await conn.execute(
            f"""
        SELECT hit.analysis, c.content,c.ordinal,d.visibility,d.content_hash,
        e.operator_guidance IS NOT NULL AS guidance,
        CASE WHEN d.visibility='PUBLIC' THEN m.entry->>'title'
             ELSE e.title||' v'||e.number END AS title
        FROM jsonb_to_recordset(%(refs)s) hit(analysis uuid,doc uuid,ordinal int,digest text)
        JOIN knowledge_documents d ON d.id=hit.doc AND d.content_hash=hit.digest
        JOIN knowledge_chunks c ON c.document_id=d.id AND c.municipality_id=d.municipality_id
            AND c.ordinal=hit.ordinal
        {PUBLICATION_JOIN}
        WHERE d.municipality_id=%(tenant)s AND d.active AND d.approved_at<=now()
          AND d.embedding_version=%(version)s AND (
            (d.visibility='PUBLIC' AND ({PUBLICATION_FILTER}))
            OR (({INTERNAL_FILTER}) AND
               (e.operator_guidance IS NOT NULL OR e.department_id=%(assigned)s)))
        ORDER BY hit.analysis,d.visibility""",
            dict(
                refs=Jsonb(refs),
                registry=REGISTRY_KEY,
                tenant=actor.municipality_id,
                version=VERSION,
                admin=actor.role == "ADMIN",
                dept=actor.department_id,
                assigned=department,
            ),
        )
    ).fetchall()
    index = {row["id"]: row for row in analyses}
    for item in sources:
        if item["title"]:
            index[item.pop("analysis")]["sources"].append(item)
