"""Durable publication of immutable, administrator-approved Markdown versions."""

import asyncio
import logging
import re
from hashlib import sha256
from typing import Protocol
from uuid import uuid4

from psycopg.rows import DictRow

from balagh.knowledge.publication import Block, Citation, Document, passages
from balagh.processing.database import Database
from balagh.processing.usage import execution

logger = logging.getLogger(__name__)


class Indexer(Protocol):
    def passage_tokens(self, text: str) -> int: ...
    def encode_many(self, texts: list[str], *, query: bool = False) -> list[str]: ...


def prepare(
    job: DictRow, encoder: Indexer, *, separate_sections: bool = False
) -> list[tuple[str, str]]:
    key = "edition-" + str(job["series"])
    title = job["title"]
    # Only text is stored here. Publication scope is independently enforced by SQL.
    label = Citation(source_id=key, title=title, verification="GENERAL_GUIDANCE")
    parts = re.split(r"(?m)^#{1,6} +(.+)$", job["markdown"])
    blocks = [Block(title, parts[0], label)]
    for i in range(1, len(parts), 2):
        blocks.append(Block(title + " › " + parts[i], parts[i + 1], label))
    groups = [[block] for block in blocks] if separate_sections else [blocks]
    texts = [
        text
        for group in groups
        for text, _ in passages(Document(key, title, group), encoder.passage_tokens)
    ]
    if not texts or len(texts) > 128:
        raise ValueError("Unsupported document size")
    return list(zip(texts, encoder.encode_many(texts), strict=True))


async def index_one(db: Database, encoder: Indexer, version: str) -> bool:
    token = uuid4()
    async with db.transaction() as conn:
        await conn.execute("""UPDATE knowledge_editions SET state='FAILED',token=NULL
            WHERE state='INDEXING' AND attempts=3 AND due_at<=now()""")
        job = await (
            await conn.execute(
                """WITH pick AS (
            SELECT id FROM knowledge_editions WHERE state IN ('QUEUED','INDEXING')
            AND attempts<3 AND due_at<=now() ORDER BY due_at,id LIMIT 1 FOR UPDATE SKIP LOCKED)
            UPDATE knowledge_editions e SET state='INDEXING',token=%s,attempts=attempts+1,
            due_at=now()+interval '5 minutes' FROM pick WHERE e.id=pick.id RETURNING e.*""",
                (token,),
            )
        ).fetchone()
    if not job:
        return False
    try:
        async with execution(db, job["municipality_id"], job["id"], "index"):
            chunks = await asyncio.to_thread(prepare, job, encoder, separate_sections=True)
    except Exception as exc:
        logger.warning("edition_index_failed error=%s", type(exc).__name__)
        async with db.transaction() as conn:
            await conn.execute(
                """UPDATE knowledge_editions SET token=NULL,
                state=CASE WHEN attempts=3 THEN 'FAILED' ELSE 'QUEUED' END,
                due_at=now()+interval '30 seconds' WHERE id=%s AND token=%s""",
                (job["id"], token),
            )
        return True
    async with db.transaction() as conn:
        await conn.execute("SET LOCAL search_path TO pg_catalog,public,extensions")
        tenant, series, doc = job["municipality_id"], job["series"], job["id"]
        locked = await (
            await conn.execute(
                """SELECT id FROM knowledge_editions WHERE id=%s
            AND state='INDEXING' AND due_at>now() AND token=%s FOR UPDATE""",
                (doc, token),
            )
        ).fetchone()
        if not locked:
            return True
        key = "edition-" + str(series)
        await conn.execute(
            """UPDATE knowledge_documents SET active=false
            WHERE municipality_id=%s AND source_key=%s AND edition_id IS NOT NULL AND active""",
            (tenant, key),
        )
        await conn.execute(
            """UPDATE knowledge_editions SET state='RETIRED'
            WHERE municipality_id=%s AND series=%s AND state='ACTIVE'""",
            (tenant, series),
        )
        await conn.execute(
            """INSERT INTO knowledge_documents(id,municipality_id,source_key,title,
            content_hash,embedding_version,visibility,active,approved_at,edition_id)
            VALUES(%s,%s,%s,%s,%s,%s,%s,true,%s,%s)""",
            (
                doc,
                tenant,
                key,
                job["title"],
                sha256(job["markdown"].encode()).hexdigest(),
                version,
                job["visibility"],
                job["approved_at"],
                doc,
            ),
        )
        async with conn.cursor() as cur:
            await cur.executemany(
                """INSERT INTO knowledge_chunks
                (municipality_id,document_id,ordinal,content,embedding)
                VALUES(%s,%s,%s,%s,%s::vector)""",
                [(tenant, doc, i, text, vector) for i, (text, vector) in enumerate(chunks)],
            )
        await conn.execute(
            "UPDATE knowledge_editions SET state='ACTIVE',token=NULL WHERE id=%s", (doc,)
        )
    return True


async def run_editions(db: Database, encoder: Indexer, version: str, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            if await index_one(db, encoder, version):
                continue
        except Exception as exc:
            logger.warning("edition_queue_unavailable error=%s", type(exc).__name__)
        try:
            await asyncio.wait_for(stop.wait(), timeout=15)
        except TimeoutError:
            pass
