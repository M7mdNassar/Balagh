"""Explicit operator publication of the owner-reviewed Jenin employee pack."""

import argparse
import asyncio
import hashlib
import re
from pathlib import Path
from uuid import UUID, uuid4, uuid5

from dotenv import dotenv_values
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb

from balagh.knowledge.editions import Indexer, prepare
from balagh.knowledge.model import VERSION
from balagh.pilot_preflight import target_dsn
from balagh.processing.database import Database

FILES = (
    "01_role_boundaries",
    "02_intake_classification",
    "03_department_routing",
    "04_field_inspection",
    "05_case_lifecycle",
    "06_department_playbooks",
    "07_privacy_security_ai",
    "08_escalation",
    "09_reporting_qa",
)


def documents(folder: Path) -> dict[str, str]:
    result = {}
    if folder.name != "documents" or folder.is_symlink():
        raise ValueError("Expected employee documents directory")
    for key in FILES:
        path = folder / (key + ".md")
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 128000:
            raise ValueError("Invalid employee source")
        raw = path.read_text(encoding="utf-8-sig").strip()
        if not re.match(r"^# [^\n]{1,100}\n", raw) or "\n## " not in raw or len(raw) > 32000:
            raise ValueError("Expected a title and named sections")
        result[key] = raw
    return result


def fingerprint(pack: dict[str, str]) -> str:
    return hashlib.sha256(repr(sorted(pack.items())).encode()).hexdigest()


async def publish(db: Database, pack: dict[str, str], approval: str, encoder: Indexer) -> int:
    if approval != fingerprint(pack):
        raise ValueError("Source set changed after approval")
    async with db.transaction() as conn:
        row = await (
            await conn.execute("""SELECT id FROM municipalities
            WHERE code='jenin-municipality' AND is_active""")
        ).fetchone()
        if not row:
            raise ValueError("Wrong municipality")
        tenant: UUID = row["id"]
        existing = await (
            await conn.execute(
                """SELECT e.id,e.series,e.number,e.state,d.content_hash,
            d.embedding_version,d.active FROM knowledge_editions e JOIN knowledge_documents d
            ON d.edition_id=e.id WHERE e.municipality_id=%s AND e.operator_guidance IS NOT NULL
            ORDER BY e.number""",
                (tenant,),
            )
        ).fetchall()
    latest = {r["series"]: r for r in existing}
    prepared = []
    for key, raw in pack.items():
        series = uuid5(tenant, "employee-guidance:" + key)
        digest = hashlib.sha256(raw.encode()).hexdigest()
        old = latest.get(series)
        if old and old["content_hash"] == digest and old["embedding_version"] == VERSION:
            if not old["active"] or old["state"] != "ACTIVE":
                raise ValueError("Withdrawn versions require manual review")
            continue
        title, body = raw.split("\n", 1)
        job: DictRow = dict(series=series, title=title[2:], markdown=body.strip())
        chunks = await asyncio.to_thread(prepare, job, encoder, separate_sections=True)
        prepared.append((key, job, digest, old, chunks))
    if not prepared:
        return 0
    async with db.transaction() as conn:
        await conn.execute("SET LOCAL search_path TO pg_catalog,public,extensions")
        await conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", ("library:" + str(tenant),)
        )
        for key, job, digest, old, chunks in prepared:
            doc = uuid4()
            series = job["series"]
            number = 1
            if old:
                number = old["number"] + 1
                changed = await conn.execute(
                    """UPDATE knowledge_editions SET state='RETIRED'
                    WHERE id=%s AND municipality_id=%s AND series=%s AND state='ACTIVE'
                    AND visibility='INTERNAL' AND operator_guidance IS NOT NULL""",
                    (old["id"], tenant, series),
                )
                if changed.rowcount != 1:
                    raise ValueError("Publication conflict")
                await conn.execute(
                    """UPDATE knowledge_documents SET active=false
                   WHERE edition_id=%s AND municipality_id=%s AND visibility='INTERNAL'""",
                    (old["id"], tenant),
                )
            await conn.execute(
                """INSERT INTO knowledge_editions(id,municipality_id,series,
                number,title,markdown,visibility,operator_guidance,approved_at,state)
                VALUES(%s,%s,%s,%s,%s,%s,'INTERNAL',%s,now(),'ACTIVE')""",
                (doc, tenant, series, number, job["title"], job["markdown"], approval),
            )
            await conn.execute(
                """INSERT INTO knowledge_documents(id,municipality_id,source_key,
                title,content_hash,embedding_version,visibility,active,edition_id)
                VALUES(%s,%s,%s,%s,%s,%s,'INTERNAL',false,%s)""",
                (doc, tenant, "employee-" + key, job["title"], digest, VERSION, doc),
            )
            async with conn.cursor() as cur:
                await cur.executemany(
                    """INSERT INTO knowledge_chunks
                    (municipality_id,document_id,ordinal,content,embedding)
                    VALUES(%s,%s,%s,%s,%s::vector)""",
                    [(tenant, doc, i, t, v) for i, (t, v) in enumerate(chunks)],
                )
            await conn.execute("UPDATE knowledge_documents SET active=true WHERE id=%s", (doc,))
            await conn.execute(
                """INSERT INTO audit_logs
                (municipality_id,actor_type,entity_type,entity_id,action,metadata)
                VALUES(%s,'DEPLOYER','KNOWLEDGE',%s,'GUIDANCE_PUBLISHED',%s)""",
                (
                    tenant,
                    doc,
                    Jsonb(
                        dict(
                            source=key,
                            approval=approval,
                            official=False,
                            scope="MUNICIPAL_STAFF",
                            version=number,
                            chunks=len(chunks),
                        )
                    ),
                ),
            )
    return sum(len(x[-1]) for x in prepared)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--approved-sha256")
    parser.add_argument("--project-ref")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[4]
    pack = documents(root / "knowledge_base/jenin_employees/documents")
    if not args.approved_sha256:
        print(fingerprint(pack))
        return
    from balagh.knowledge.embeddings import shared

    local = dotenv_values(root / ".env", interpolate=False)
    runtime = dotenv_values(
        Path.home() / ".local/share/balagh/production-runtime.env", interpolate=False
    )
    db = Database(target_dsn(local["DATABASE_URL"] or "", args.project_ref or ""))
    encoder = shared(Path(runtime["BALAGH_EMBEDDING_MODEL_DIR"] or ""))
    print("New chunks:", asyncio.run(publish(db, pack, args.approved_sha256, encoder)))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        raise SystemExit("Employee publication failed: " + type(error).__name__) from None
