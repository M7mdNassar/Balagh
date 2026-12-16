"""Tenant-scoped cosine and Arabic full-text retrieval over the pilot corpus."""

import re
from dataclasses import dataclass
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import DictRow

from balagh.knowledge.publication import PUBLICATION_FILTER, REGISTRY_KEY
from balagh.processing.database import Database

LETTERS = "أإآٱى"
NORMALIZED = "ااااي"
MARKS = r"[ً-ْٰـ]"
STOP_WORDS = ["ما", "هل", "من", "في", "عن", "علي", "الي", "كيف", "متي", "هو", "هي", "هذا", "هذه"]

PUBLICATION_JOIN = """
    LEFT JOIN knowledge_editions e ON e.id=d.edition_id AND e.municipality_id=d.municipality_id
    LEFT JOIN app_config AS cfg ON cfg.municipality_id=d.municipality_id AND cfg.key=%(registry)s
    CROSS JOIN LATERAL (
        SELECT CASE WHEN d.edition_id IS NULL THEN cfg.value->'documents'->(d.id::text)->c.ordinal
         WHEN e.state='ACTIVE' AND e.visibility='PUBLIC' AND e.approved_at<=now()
         THEN jsonb_build_object('source_id',d.source_key,'title',e.title||' v'||e.number,
           'approval','APPROVED','verification','GENERAL_GUIDANCE','visibility','PUBLIC',
           'audience','CITIZEN','status','ACTIVE','valid_until',e.valid_until) END AS entry
    ) AS m
"""


# Shared by retrieval, the pre-provider authorization check and result delivery.
INTERNAL_FILTER = """
 d.visibility='INTERNAL' AND e.visibility='INTERNAL' AND e.state='ACTIVE'
 AND e.approved_at<=now() AND d.active AND d.approved_at<=now()
 AND (e.valid_until IS NULL OR e.valid_until>(now() AT TIME ZONE 'Asia/Hebron')::date)
 AND (e.operator_guidance IS NOT NULL OR %(admin)s OR e.department_id=%(dept)s)
"""


@dataclass(frozen=True)
class StaffScope:
    admin: bool
    department: UUID | None


def cited_section(content: str, quote: str) -> str | None:
    """Locate the complete supporting passage within a multi-section chunk."""
    heading = None
    for block in content.split("\n\n"):
        first = block.partition("\n")[0]
        if " › " in first:
            heading = first.rsplit(" › ", 1)[-1][:120]
        if not quote or quote in " ".join(block.split()):
            return heading
    return None


async def retrieve(
    database: Database,
    tenant: UUID,
    version: str,
    embedding: str,
    question: str,
    *,
    staff: StaffScope | None = None,
) -> list[DictRow]:
    normalized = re.sub(MARKS, "", question.translate(str.maketrans(LETTERS, NORMALIZED)))
    async with database.transaction() as conn:
        await conn.execute("SET LOCAL search_path TO pg_catalog,public,extensions")
        return await (
            await conn.execute(
                f"""WITH query AS (
                    SELECT to_tsquery('simple', string_agg(quote_literal(term), ' | ')) AS terms
                    FROM unnest(tsvector_to_array(to_tsvector('simple', %(question)s))) AS term
                    WHERE length(term)>1 AND term <> ALL(%(stop)s)
                ), candidates AS MATERIALIZED (
                    SELECT c.document_id,c.ordinal,c.content,d.content_hash,
                           d.title AS document_title,e.operator_guidance, e.number,
                           m.entry->>'source_id' AS source_id,m.entry->>'title' AS title,
                           m.entry->>'url' AS source_url,m.entry->>'verification' AS verification,
                           c.embedding <=> %(embedding)s::vector AS distance,
                           GREATEST(ts_rank(c.lexical,query.terms),
                             ts_rank(to_tsvector('simple',translate(
                               regexp_replace(c.content,%(marks)s,'','g'),
                               %(letters)s,%(normalized)s)),query.terms)) AS lexical_score
                    FROM knowledge_chunks c JOIN knowledge_documents d
                      ON (d.municipality_id,d.id)=(c.municipality_id,c.document_id)
                    {PUBLICATION_JOIN}
                    CROSS JOIN query
                    WHERE d.municipality_id=%(tenant)s AND d.active
                      AND d.approved_at<=now() AND d.embedding_version=%(version)s
                      AND ((NOT %(staff)s AND d.visibility='PUBLIC' AND ({PUBLICATION_FILTER}))
                       OR (%(staff)s AND ({INTERNAL_FILTER})))
                ), vector_hits AS (
                    SELECT document_id,ordinal,
                           row_number() OVER (ORDER BY distance,document_id,ordinal) AS rank
                    FROM candidates ORDER BY distance,document_id,ordinal LIMIT 20
                ), lexical_hits AS (
                    SELECT document_id,ordinal,
                           row_number() OVER (
                             ORDER BY lexical_score DESC,document_id,ordinal
                           ) AS rank
                    FROM candidates WHERE lexical_score>0
                    ORDER BY lexical_score DESC,document_id,ordinal LIMIT 20
                )
                SELECT candidates.* FROM candidates
                LEFT JOIN vector_hits USING (document_id,ordinal)
                LEFT JOIN lexical_hits USING (document_id,ordinal)
                WHERE vector_hits.rank IS NOT NULL OR lexical_hits.rank IS NOT NULL
                ORDER BY COALESCE(1.0/(60+vector_hits.rank),0)
                       + COALESCE(1.0/(60+lexical_hits.rank),0) DESC,
                         distance,document_id,ordinal LIMIT 8""",
                {
                    "staff": staff is not None,
                    "admin": staff.admin if staff else False,
                    "dept": staff.department if staff else None,
                    "question": normalized,
                    "embedding": embedding,
                    "tenant": tenant,
                    "version": version,
                    "stop": STOP_WORDS,
                    "registry": REGISTRY_KEY,
                    "marks": MARKS,
                    "letters": LETTERS,
                    "normalized": NORMALIZED,
                },
            )
        ).fetchall()


async def sources_active(database: Database, tenant: UUID, ids: list[UUID]) -> bool:
    async with database.transaction() as conn:
        return await sources_active_in_transaction(conn, tenant, ids)


async def sources_active_in_transaction(
    conn: AsyncConnection[DictRow], tenant: UUID, ids: list[UUID]
) -> bool:
    rows = await (
        await conn.execute(
            f"""SELECT d.id
                FROM knowledge_documents d JOIN knowledge_chunks c
                  ON (d.municipality_id,d.id)=(c.municipality_id,c.document_id)
                {PUBLICATION_JOIN}
                WHERE d.municipality_id=%(tenant)s AND d.active AND d.visibility='PUBLIC'
                  AND d.approved_at<=now() AND d.id=ANY(%(ids)s)
                GROUP BY d.id HAVING bool_and(({PUBLICATION_FILTER}) IS TRUE)""",
            {"tenant": tenant, "ids": ids, "registry": REGISTRY_KEY},
        )
    ).fetchall()
    return len(rows) == len(set(ids))
