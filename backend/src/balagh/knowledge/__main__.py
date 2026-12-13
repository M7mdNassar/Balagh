"""Index explicitly approved Markdown using the existing municipality knowledge tables."""

import argparse
import asyncio
import hashlib
import json
import re
from datetime import date
from pathlib import Path
from uuid import UUID

from psycopg import AsyncConnection
from psycopg import Error as DatabaseError
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, TypeAdapter, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from balagh.core.config import ENV_FILE
from balagh.knowledge.embeddings import VERSION, Encoder
from balagh.knowledge.jenin import prepare
from balagh.knowledge.publication import REGISTRY_KEY, Block, Citation, Document, passages
from balagh.processing.database import Database


class Operator(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(Path.home() / ".local/share/balagh/production-runtime.env", ENV_FILE),
        extra="ignore",
        hide_input_in_errors=True,
    )
    database_url: str = Field(repr=False)
    intake_municipality_id: UUID
    balagh_embedding_model_dir: Path | None = None


class PublicSource(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(pattern=r"^[a-z0-9-]{1,80}$")
    path: Path
    title: str = Field(min_length=1, max_length=100)
    url: HttpUrl | None = None
    approved: bool
    valid_from: date | None = None
    valid_until: date | None = None


def from_manifest(root: Path, manifest: Path) -> list[Document]:
    entries = TypeAdapter(list[PublicSource]).validate_json(manifest.read_bytes())
    documents = []
    for entry in entries:
        if not entry.approved or entry.path.is_absolute():
            raise ValueError("Select explicitly approved Markdown using a relative path.")
        path = (root / entry.path).resolve(strict=True)
        if (
            not path.is_relative_to(root)
            or path.suffix.lower() != ".md"
            or "config" in path.relative_to(root).parts[:-1]
            or path.name.startswith("00_")
            or path.stat().st_size > 256_000
        ):
            raise ValueError("Document is outside the eligible Markdown set.")
        url = entry.url
        if url and (
            url.scheme != "https" or url.username or url.password or url.query or url.fragment
        ):
            raise ValueError("Choose a public HTTPS source link without parameters.")
        citation = Citation(
            source_id=entry.key,
            title=entry.title,
            url=str(url) if url else None,
            verification="GENERAL_GUIDANCE",
            valid_from=entry.valid_from,
            valid_until=entry.valid_until,
        )
        raw = path.read_text(encoding="utf-8")
        sections = re.split(r"(?m)^#{1,6} (.+)$", raw)
        blocks = [Block(entry.title, sections[0], citation)] if sections[0].strip() else []
        blocks.extend(
            Block(f"{entry.title} › {heading}", body, citation)
            for heading, body in zip(sections[1::2], sections[2::2], strict=True)
            if body.strip()
        )
        documents.append(Document(entry.key, entry.title, blocks))
    return documents


async def active(conn: AsyncConnection[DictRow], tenant: UUID) -> dict[str, DictRow]:
    rows = await (
        await conn.execute(
            """SELECT id,source_key,content_hash,embedding_version FROM knowledge_documents
           WHERE municipality_id=%s AND active AND edition_id IS NULL""",
            (tenant,),
        )
    ).fetchall()
    return {row["source_key"]: row for row in rows}


async def publication_registry(conn: AsyncConnection[DictRow], tenant: UUID) -> dict[str, object]:
    row = await (
        await conn.execute(
            "SELECT value FROM app_config WHERE municipality_id=%s AND key=%s",
            (tenant, REGISTRY_KEY),
        )
    ).fetchone()
    if row is None:
        return {}
    value = row["value"]
    if not isinstance(value, dict) or not isinstance(value.get("documents"), dict):
        raise ValueError("Unrecognized publication registry.")
    return dict(value["documents"])


async def save_registry(
    conn: AsyncConnection[DictRow], tenant: UUID, documents: dict[str, object]
) -> None:
    await conn.execute(
        """INSERT INTO app_config (municipality_id,key,value,category,description)
           VALUES (%s,%s,%s,'KNOWLEDGE','Approved citizen source metadata by version and ordinal')
           ON CONFLICT (municipality_id,key) DO UPDATE SET value=EXCLUDED.value""",
        (tenant, REGISTRY_KEY, Jsonb({"documents": documents})),
    )


async def publication_lock(conn: AsyncConnection[DictRow], tenant: UUID) -> None:
    await conn.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
        (f"{REGISTRY_KEY}:{tenant}",),
    )


async def retire(conn: AsyncConnection[DictRow], tenant: UUID, document: UUID) -> None:
    await conn.execute(
        "UPDATE knowledge_documents SET active=false WHERE municipality_id=%s AND id=%s",
        (tenant, document),
    )
    await conn.execute(
        "DELETE FROM knowledge_chunks WHERE municipality_id=%s AND document_id=%s",
        (tenant, document),
    )


async def index(
    db: Database,
    tenant: UUID,
    documents: list[Document],
    model_path: Path,
    *,
    jenin: bool,
) -> None:
    if not documents or len({d.key for d in documents}) != len(documents):
        raise ValueError("Choose distinct, non-empty documents.")
    async with db.transaction() as conn:
        if jenin:
            municipality = await (
                await conn.execute(
                    "SELECT code FROM municipalities WHERE id=%s AND is_active", (tenant,)
                )
            ).fetchone()
            if not municipality or municipality["code"] != "jenin-municipality":
                raise ValueError("Jenin publication requires the active Jenin municipality.")
        existing = await active(conn, tenant)
        registered = await publication_registry(conn, tenant)
    encoder = await asyncio.to_thread(Encoder, model_path)
    changed = []
    for document in documents:
        parts = passages(document, encoder.passage_tokens)
        if not parts or len(parts) > 500 or any("\x00" in text for text, _ in parts):
            raise ValueError("Invalid or empty knowledge document.")
        metadata = [citation.model_dump(mode="json") for _, citation in parts]
        contents = [text for text, _ in parts]
        digest = hashlib.sha256(
            json.dumps([contents, metadata], sort_keys=True).encode()
        ).hexdigest()
        current = existing.get(document.key)
        if (
            current
            and current["content_hash"] == digest
            and current["embedding_version"] == VERSION
            and registered.get(str(current["id"])) == metadata
        ):
            print(f"{document.key}: unchanged ({len(parts)} chunks)")
            continue
        vectors = await asyncio.to_thread(encoder.encode_many, contents)
        changed.append((document, digest, contents, vectors, metadata))
    if not changed:
        return
    async with db.transaction() as conn:
        await conn.execute("SET LOCAL search_path TO pg_catalog,public,extensions")
        await publication_lock(conn, tenant)
        latest = await active(conn, tenant)
        if any(latest.get(d.key) != existing.get(d.key) for d, *_ in changed):
            raise ValueError("A selected publication was changed concurrently. Retry indexing.")
        registry = await publication_registry(conn, tenant)
        for document, digest, contents, vectors, metadata in changed:
            current = latest.get(document.key)
            if current:
                previous = current["id"]
                await retire(conn, tenant, previous)
                registry.pop(str(previous), None)
            row = await (
                await conn.execute(
                    """INSERT INTO knowledge_documents
                   (municipality_id,source_key,title,content_hash,embedding_version,active)
                   VALUES (%s,%s,%s,%s,%s,true) RETURNING id""",
                    (tenant, document.key, document.title, digest, VERSION),
                )
            ).fetchone()
            assert row is not None
            await conn.cursor().executemany(
                """INSERT INTO knowledge_chunks
                   (municipality_id,document_id,ordinal,content,embedding)
                   VALUES (%s,%s,%s,%s,%s::vector)""",
                [
                    (tenant, row["id"], n, text, vector)
                    for n, (text, vector) in enumerate(zip(contents, vectors, strict=True))
                ],
            )
            registry[str(row["id"])] = metadata
        await save_registry(conn, tenant, registry)
    for document, _, contents, _, _ in changed:
        print(f"{document.key}: indexed {len(contents)} chunks")


async def main(args: argparse.Namespace) -> None:
    settings = Operator()
    tenant = settings.intake_municipality_id
    db = Database(settings.database_url.replace("postgresql+psycopg://", "postgresql://", 1))
    if args.jenin or args.manifest:
        model_dir = settings.balagh_embedding_model_dir
        if not model_dir:
            raise ValueError("Set BALAGH_EMBEDDING_MODEL_DIR.")
        documents = (
            prepare(args.jenin) if args.jenin else from_manifest(args.root.resolve(), args.manifest)
        )
        await index(db, tenant, documents, model_dir, jenin=bool(args.jenin))
        return
    if not re.fullmatch(r"[a-z0-9-]{1,80}", args.withdraw):
        raise ValueError("Invalid source key.")
    async with db.transaction() as conn:
        await publication_lock(conn, tenant)
        current = (await active(conn, tenant)).get(args.withdraw)
        if current is None:
            print("No active source matched.")
            return
        await retire(conn, tenant, current["id"])
        registry = await publication_registry(conn, tenant)
        registry.pop(str(current["id"]), None)
        await save_registry(conn, tenant, registry)
    print("Source withdrawn.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--jenin", type=Path, help="Root of the reviewed Jenin corpus.")
    actions.add_argument("--manifest", type=Path)
    actions.add_argument("--withdraw")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    try:
        asyncio.run(main(parser.parse_args()))
    except (ValidationError, DatabaseError, OSError) as error:
        parser.exit(1, f"Knowledge operation stopped ({type(error).__name__}).\n")
    except ValueError as error:
        parser.exit(1, f"Knowledge operation stopped ({type(error).__name__}). {error}\n")
