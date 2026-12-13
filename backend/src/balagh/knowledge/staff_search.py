"""Worker stores only ranked references. FastAPI rechecks scope before showing text."""

import asyncio
import logging
from uuid import uuid4

from psycopg.types.json import Jsonb

from balagh.knowledge.search import StaffScope, retrieve
from balagh.knowledge.service import Embedder, topics
from balagh.processing.database import Database

logger = logging.getLogger(__name__)


async def search_one(db: Database, encoder: Embedder, version: str) -> bool:
    token = uuid4()
    async with db.transaction() as conn:
        await conn.execute("DELETE FROM staff_searches WHERE expires_at<=now()")
        job = await (
            await conn.execute(
                """WITH pick AS (
            SELECT request_id FROM staff_searches WHERE matches IS NULL AND attempts<3
            AND due_at<=now() ORDER BY due_at LIMIT 1 FOR UPDATE SKIP LOCKED)
            UPDATE staff_searches s SET token=%s,due_at=now()+interval '30 seconds',
            attempts=attempts+1 FROM pick WHERE s.request_id=pick.request_id RETURNING s.*""",
                (token,),
            )
        ).fetchone()
    if not job:
        return False
    question = job["question"]
    vector = await asyncio.to_thread(encoder.encode, question, query=True)
    rows = await retrieve(
        db,
        job["municipality_id"],
        version,
        vector,
        question,
        staff=StaffScope(job["admin"], job["department_id"]),
    )
    # Display exact excerpts only. Never submit staff text or internal sources to Groq.
    terms = topics(question)
    matches = [
        dict(doc=str(r["document_id"]), ordinal=r["ordinal"])
        for r in rows
        if r["lexical_score"] > 0 or terms & topics(r["content"])
    ]
    async with db.transaction() as conn:
        await conn.execute(
            """UPDATE staff_searches SET matches=%s,question='',token=NULL
            WHERE token=%s AND due_at>now() AND expires_at>now()""",
            (Jsonb(matches), token),
        )
    return True


async def run_searches(db: Database, encoder: Embedder, version: str, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            if await search_one(db, encoder, version):
                continue
        except Exception as exc:
            logger.warning("staff_search_unavailable error=%s", type(exc).__name__)
        try:
            await asyncio.wait_for(stop.wait(), timeout=5)
        except TimeoutError:
            pass
