"""Operator-only indexing of explicitly approved public Markdown files."""

import argparse
import asyncio
import hashlib
import re
from pathlib import Path
from uuid import UUID

from psycopg import Error as DatabaseError
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, TypeAdapter, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from balagh.core.config import ENV_FILE
from balagh.knowledge.embeddings import VERSION, Encoder
from balagh.processing.database import Database


class Operator(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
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


def chunks(document: str) -> list[str]:
    # Overlap a short tail and prefer paragraph/whitespace boundaries.
    text = re.sub(r"[^\S\n]+", " ", document).strip()
    output = []
    while len(text) > 780:
        end = text.rfind("\n\n", 400, 780)
        if end == -1:
            end = text.rfind(" ", 400, 780)
        end = end if end > 0 else 780
        output.append(text[:end].strip())
        text = text[end - 100 :].strip()
    if text:
        output.append(text)
    return output


def vectorize(encoder: Encoder, parts: list[str]) -> list[tuple[str, str]]:
    return [(part, encoder.encode(part, query=False)) for part in parts]


async def index(
    db: Database, tenant: UUID, root: Path, sources: list[PublicSource], model_path: Path | None
) -> None:
    if not model_path:
        raise ValueError("Set BALAGH_EMBEDDING_MODEL_DIR")
    if len({source.key for source in sources}) != len(sources):
        raise ValueError("Duplicate source key")
    entries = []
    for source in sources:
        if not source.approved:
            raise ValueError("Every selected document requires explicit public approval")
        url = source.url
        if url and (
            url.scheme != "https" or url.username or url.password or url.query or url.fragment
        ):
            raise ValueError("Source links require public HTTPS and no credentials or parameters")
        if source.path.is_absolute():
            raise ValueError("Use relative document paths")
        path = (root / source.path).resolve(strict=True)
        if not path.is_relative_to(root) or path.suffix.lower() != ".md":
            raise ValueError("Expected a Markdown source contained within the chosen root")
        if path.stat().st_size > 256_000:
            raise ValueError("Document exceeds the indexing limit")
        text = path.read_text()
        parts = chunks(text)
        if not parts or len(parts) > 500 or "\x00" in text or "\x00" in source.title:
            raise ValueError("Invalid knowledge document")
        manifest = [text, source.title, str(url) if url else ""]
        digest = hashlib.sha256("\x00".join(manifest).encode()).hexdigest()
        entries.append((source, parts, digest))
    encoder = None
    for source, parts, digest in entries:
        async with db.transaction() as conn:
            current = await (
                await conn.execute(
                    """SELECT id,active FROM knowledge_documents
                       WHERE municipality_id=%s AND source_key=%s AND content_hash=%s
                       AND embedding_version=%s ORDER BY active DESC,approved_at DESC LIMIT 1""",
                    (tenant, source.key, digest, VERSION),
                )
            ).fetchone()
        if current and current["active"]:
            print(f"{source.key}: unchanged")
            continue
        vectors = []
        if not current:
            if not encoder:
                encoder = await asyncio.to_thread(Encoder, model_path)
            vectors = await asyncio.to_thread(vectorize, encoder, parts)
        async with db.transaction() as conn:
            await conn.execute("SET LOCAL search_path TO pg_catalog,public,extensions")
            await conn.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (str(tenant) + source.key,)
            )
            current = await (
                await conn.execute(
                    """SELECT id,active FROM knowledge_documents
                   WHERE municipality_id=%s AND source_key=%s
                   AND content_hash=%s AND embedding_version=%s
                   ORDER BY approved_at DESC LIMIT 1""",
                    (tenant, source.key, digest, VERSION),
                )
            ).fetchone()
            if current and current["active"]:
                continue
            await conn.execute(
                """UPDATE knowledge_documents SET active=false
                   WHERE municipality_id=%s AND source_key=%s AND active""",
                (tenant, source.key),
            )
            if current:
                await conn.execute(
                    "UPDATE knowledge_documents SET active=true WHERE id=%s", (current["id"],)
                )
                print(f"{source.key}: reused approved version")
                continue
            if not vectors:
                raise ValueError("Document version changed during indexing. Retry the manifest.")
            row = await (
                await conn.execute(
                    """INSERT INTO knowledge_documents (municipality_id,source_key,title,source_url,
                       content_hash,embedding_version,active) VALUES (%s,%s,%s,%s,%s,%s,true)
                   RETURNING id""",
                    (
                        tenant,
                        source.key,
                        source.title,
                        str(source.url) if source.url else None,
                        digest,
                        VERSION,
                    ),
                )
            ).fetchone()
            assert row is not None
            await conn.cursor().executemany(
                """INSERT INTO knowledge_chunks
                       (municipality_id,document_id,ordinal,content,embedding)
                   VALUES (%s,%s,%s,%s,%s::vector)""",
                [(tenant, row["id"], n, part, vector) for n, (part, vector) in enumerate(vectors)],
            )
        print(f"{source.key}: indexed {len(parts)} chunks")


async def main(args: argparse.Namespace) -> None:
    settings = Operator()
    dsn = settings.database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    db = Database(dsn)
    if args.manifest:
        sources = TypeAdapter(list[PublicSource]).validate_json(args.manifest.read_bytes())
        await index(
            db,
            settings.intake_municipality_id,
            args.root.resolve(),
            sources,
            settings.balagh_embedding_model_dir,
        )
    else:
        if not re.fullmatch(r"[a-z0-9-]{1,80}", args.withdraw):
            raise ValueError("Invalid source key")
        async with db.transaction() as conn:
            await conn.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                (str(settings.intake_municipality_id) + args.withdraw,),
            )
            result = await conn.execute(
                """UPDATE knowledge_documents SET active=false
                   WHERE municipality_id=%s AND source_key=%s AND active""",
                (settings.intake_municipality_id, args.withdraw),
            )
        print("Source withdrawn" if result.rowcount else "No active source matched")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--manifest", type=Path)
    actions.add_argument("--withdraw")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    try:
        asyncio.run(main(parser.parse_args()))
    except (ValidationError, DatabaseError, ValueError, OSError) as error:
        parser.exit(1, f"Knowledge operation stopped ({type(error).__name__}).\n")
