"""Bounded duplicate ranking. Scores are evidence for staff, never decisions."""

import asyncio
import logging
from uuid import uuid4

from psycopg import AsyncConnection, Error
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb

from balagh.knowledge.editions import Indexer
from balagh.knowledge.model import VERSION
from balagh.processing.database import Database
from balagh.processing.usage import execution
from balagh.staff.auth import Actor
from balagh.staff.reports import scope, scope_args

logger = logging.getLogger(__name__)


async def rank(
    conn: AsyncConnection[DictRow],
    report: DictRow,
    actor: Actor | None = None,
    *,
    semantic: bool = True,
) -> list[DictRow]:
    await conn.execute("SET LOCAL search_path TO pg_catalog,public,extensions")
    tenant = report["municipality_id"]
    config = await (
        await conn.execute(
            """SELECT (jsonb_object_agg(key,value)->'duplicate_detection') AS value,
                bool_or(key='ai_controls' AND value->'disabled' ? 'semantic') AS paused
            FROM app_config WHERE municipality_id=%s
            AND key IN ('duplicate_detection','ai_controls')""",
            (tenant,),
        )
    ).fetchone()
    if config and config["paused"]:
        semantic = False
    settings = config["value"] if config and isinstance(config["value"], dict) else {}

    def limit(name: str, default: int, maximum: int) -> int:
        v = settings.get(name)
        return v if isinstance(v, int) and 1 <= v <= maximum else default

    radius = limit("radius_m", 150, 5000)
    days = limit("days", 90, 365)
    cutoff = limit("threshold_percent", 55, 100) / 100
    permission = scope(actor) if actor else "r.municipality_id=%s"
    args = scope_args(actor) if actor else (tenant,)
    reviewed = (
        """AND NOT EXISTS(SELECT FROM ai_suggestion_decisions s
         WHERE s.report_id=a.id AND s.dismissed_report_id=r.id)
         AND NOT EXISTS(SELECT FROM report_relationships h
         WHERE h.secondary_report_id=a.id AND h.primary_report_id=r.id)"""
        if actor
        else ""
    )
    similarity = (
        """CASE WHEN x.model=y.model AND x.model=%s
        THEN greatest(0,1-(x.embedding <=> y.embedding)) END"""
        if semantic
        else "NULL::float"
    )

    def text(alias: str) -> str:
        return f"""translate(regexp_replace(lower(concat_ws(' ',{alias}.description,
            {alias}.location_text,{alias}.area)),'[ً-ْٰـ]','','g'),'أإآٱى','ااااي')"""

    # Fetch display fields only for the final authorized shortlist. Never persist
    # report text or written locations in scan results or decision evidence.
    preview = (
        """
        SELECT top_matches.*,r.received_at,left(r.description,240) AS excerpt,
               left(coalesce(nullif(r.location_text,''),r.area),120) AS place
        FROM top_matches JOIN reports r ON r.id=top_matches.id
    """
        if actor
        else "SELECT * FROM top_matches"
    )
    # C-locale pg_trgm can return zero even for identical Arabic. Count distinct
    # shared Arabic words in that case, without relying on locale word classes.
    sql = f"""WITH eligible AS (
        SELECT r.id,r.reference,r.version,r.status,
        {text("a")} AS original,{text("r")} AS candidate,
        CASE WHEN a.latitude IS NOT NULL AND r.latitude IS NOT NULL THEN
          12742000*asin(sqrt(least(1,power(sin(radians(a.latitude-r.latitude)/2),2)
          +cos(radians(a.latitude))*cos(radians(r.latitude))
          *power(sin(radians(a.longitude-r.longitude)/2),2)))) END AS metres,
        (a.category_id=r.category_id)::int AS category,
        1-extract(epoch FROM a.received_at-r.received_at)/(%s*86400.0) AS recency,
        {similarity} AS semantic
        FROM reports a JOIN reports r ON a.municipality_id=r.municipality_id
        LEFT JOIN report_embeddings x ON x.report_id=a.id
        LEFT JOIN report_embeddings y ON y.report_id=r.id
        WHERE a.id=%s AND a.municipality_id=%s AND {permission}
        AND (r.received_at,r.id)<(a.received_at,a.id)
        AND r.received_at>=a.received_at-%s*interval '1 day'
        AND r.status<>'REJECTED' AND r.closure_type IS DISTINCT FROM 'DUPLICATE_LINKED'
        AND (a.category_id=r.category_id OR EXISTS(
         SELECT FROM category_department_mappings z JOIN category_department_mappings w
         USING(municipality_id,department_id) WHERE z.category_id=a.category_id
         AND w.category_id=r.category_id AND z.municipality_id=a.municipality_id))
        {reviewed}), signals AS MATERIALIZED (
         SELECT id,reference,status,version,metres,semantic,category,recency,
           greatest(similarity(original,candidate),
           CASE WHEN original=candidate AND original<>'' THEN 1.0
             WHEN original COLLATE "C" ~ '[ء-ي]' AND similarity(original,candidate)<0.15
                  AND candidate COLLATE "C" ~ '[ء-ي]' THEN (
               SELECT CASE WHEN count(*) FILTER(WHERE sides=2)>=2
                 THEN count(*) FILTER(WHERE sides=2)::float/count(*) ELSE 0 END
               FROM (SELECT word,count(DISTINCT side) AS sides
                 FROM (VALUES (original,1),(candidate,2)) AS texts(content,side)
                 CROSS JOIN LATERAL regexp_split_to_table(content COLLATE "C",
                   '[^ء-ي]+') AS words(word)
                 WHERE length(word)>=3 GROUP BY word) overlap_words)
             ELSE 0 END,
           ts_rank_cd(to_tsvector('simple',candidate),plainto_tsquery('simple',original),32))
           AS lexical,CASE WHEN metres IS NOT NULL THEN greatest(0,1-metres/%s) END AS geo
         FROM eligible), scored AS (
            SELECT id,reference,status,version,metres,lexical,semantic,category,recency,
            CASE WHEN metres>%s THEN 'DISTANT'
                 WHEN metres IS NOT NULL AND lexical>=0.15 THEN 'NEAR_TEXT'
                 WHEN metres IS NOT NULL THEN 'NEAR'
                 WHEN lexical>=0.15 THEN 'TEXT'
                 ELSE 'MEANING_ONLY' END AS basis,
            (30*coalesce(semantic,0)+20*lexical+20*coalesce(geo,0)+15*category+15*recency)
            /(50+CASE WHEN geo IS NULL THEN 0 ELSE 20 END+
            CASE WHEN semantic IS NULL THEN 0 ELSE 30 END) AS score
            FROM signals WHERE metres<=%s OR lexical>=0.15 OR semantic>=0.7), prioritized AS (
          SELECT *,CASE basis WHEN 'NEAR_TEXT' THEN 0 WHEN 'MEANING_ONLY' THEN 2
                     WHEN 'DISTANT' THEN 3 ELSE 1 END AS tier
          FROM scored WHERE score>=%s
        ), top_matches AS (
          SELECT * FROM prioritized ORDER BY tier,score DESC,id LIMIT 8
        )
        {preview} ORDER BY tier,score DESC,top_matches.id"""
    params = (
        days,
        *((VERSION,) if semantic else ()),
        report["id"],
        tenant,
        *args,
        days,
        radius,
        radius,
        radius,
        cutoff,
    )
    try:
        async with conn.transaction():
            return await (await conn.execute(sql, params)).fetchall()
    except Error:
        if not semantic:
            raise
        logger.warning("duplicate_semantic_read_unavailable")
        return await rank(conn, report, actor, semantic=False)


def evidence(row: DictRow) -> dict[str, object]:
    return {
        "basis": row["basis"],
        "semantic_used": row["semantic"] is not None,
        **{
            k: round(float(row[k]), 4) if row[k] is not None else None
            for k in ("score", "metres", "lexical", "semantic", "category", "recency")
        },
    }


async def scan(db: Database) -> bool:
    async with db.transaction() as conn:
        report = await (
            await conn.execute("""SELECT r.id,r.municipality_id FROM report_embeddings e
            JOIN reports r ON e.report_id=r.id WHERE e.scanned_at IS NULL
            ORDER BY e.due_at LIMIT 1 FOR UPDATE OF e SKIP LOCKED""")
        ).fetchone()
        if not report:
            return False
        rows = await rank(conn, report)
        await conn.execute(
            """UPDATE report_embeddings SET scanned_at=now(),candidates=%s
            WHERE report_id=%s""",
            (Jsonb([dict(id=str(r["id"]), **evidence(r)) for r in rows]), report["id"]),
        )
        return True


async def embed(db: Database, encoder: Indexer) -> bool:
    token = uuid4()
    async with db.transaction() as conn:
        row = await (
            await conn.execute(
                """WITH pick AS (
            SELECT e.report_id FROM report_embeddings e JOIN reports r ON r.id=e.report_id
            WHERE e.attempts<3 AND e.embedding IS NULL AND e.due_at<=now()
            AND NOT EXISTS(SELECT FROM app_config c WHERE c.municipality_id=r.municipality_id
                AND c.key='ai_controls' AND c.value->'disabled' ? 'semantic')
            ORDER BY e.due_at LIMIT 1 FOR UPDATE OF e SKIP LOCKED)
            UPDATE report_embeddings e SET attempts=attempts+1,token=%s,
            due_at=now()+interval '2 minutes',last_error='INTERRUPTED'
            FROM pick JOIN reports r ON r.id=pick.report_id WHERE e.report_id=pick.report_id
            RETURNING r.description,e.report_id,r.municipality_id""",
                (token,),
            )
        ).fetchone()
    if not row:
        return False
    try:
        async with execution(db, row["municipality_id"], row["report_id"], "semantic"):
            vector = (await asyncio.to_thread(encoder.encode_many, [row["description"][:400]]))[0]
    except Exception:
        async with db.transaction() as conn:
            await conn.execute(
                """UPDATE report_embeddings SET last_error='ENCODER',token=NULL
                WHERE report_id=%s AND token=%s""",
                (row["report_id"], token),
            )
        return True
    async with db.transaction() as conn:
        await conn.execute("SET LOCAL search_path TO pg_catalog,public,extensions")
        await conn.execute(
            """UPDATE report_embeddings SET embedding=%s::vector,model=%s,
            last_error=NULL,token=NULL,scanned_at=NULL WHERE report_id=%s AND token=%s
            AND due_at>now()""",
            (vector, VERSION, row["report_id"], token),
        )
    return True


async def run_scans(db: Database, stop: asyncio.Event, encoder: Indexer | None = None) -> None:
    while not stop.is_set():
        try:
            if await (embed(db, encoder) if encoder else scan(db)):
                continue
        except Exception as exc:
            logger.warning("duplicate_scan_unavailable error=%s", type(exc).__name__)
        try:
            await asyncio.wait_for(stop.wait(), timeout=12)
        except TimeoutError:
            pass
