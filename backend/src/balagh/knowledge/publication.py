"""Publication rules for municipality-owned chunks in the existing knowledge index."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, model_validator

REGISTRY_KEY = "knowledge_citizen_publications_v1"
TARGET_TOKENS = 420
OVERLAP_TOKENS = 60


class Citation(BaseModel):
    source_id: str = Field(pattern=r"^[a-z0-9_-]{1,80}$")
    title: str = Field(min_length=1, max_length=100)
    url: str | None = Field(default=None, max_length=250)
    verification: Literal["OFFICIAL", "OFFICIAL_BUT_RECHECK", "GENERAL_GUIDANCE"]
    approval: Literal["APPROVED"] = "APPROVED"
    visibility: Literal["PUBLIC"] = "PUBLIC"
    audience: Literal["CITIZEN"] = "CITIZEN"
    status: Literal["ACTIVE"] = "ACTIVE"
    valid_from: date | None = None
    valid_until: date | None = None

    @model_validator(mode="after")
    def valid_window(self) -> "Citation":
        if self.valid_from and self.valid_until and self.valid_from >= self.valid_until:
            raise ValueError("The publication end date must follow the start date.")
        return self


@dataclass(frozen=True)
class Block:
    breadcrumb: str
    body: str
    citation: Citation


@dataclass(frozen=True)
class Document:
    key: str
    title: str
    blocks: list[Block]


def token_windows(text: str, budget: int, count: Callable[[str], int]) -> list[str]:
    """Split an overlong paragraph at word boundaries with a bounded overlap."""
    words = text.split()
    passages: list[str] = []
    start = 0
    while start < len(words):
        end = start
        while end < len(words) and count(" ".join(words[start : end + 1])) <= budget:
            end += 1
        if end == start:
            raise ValueError("A single Markdown token exceeds the passage budget.")
        passages.append(" ".join(words[start:end]))
        if end == len(words):
            break
        overlap = end
        while overlap > start + 1 and count(" ".join(words[overlap - 1 : end])) <= OVERLAP_TOKENS:
            overlap -= 1
        start = overlap
    return passages


def passages(document: Document, tokenizer: Callable[[str], int]) -> list[tuple[str, Citation]]:
    """Preserve breadcrumbs and paragraphs, with Q&A pairs kept in one unit."""
    output: list[tuple[str, Citation]] = []
    current = ""
    citation: Citation | None = None
    for block in document.blocks:
        title = block.breadcrumb
        paragraphs = block.body.strip().split("\n\n")
        for paragraph in paragraphs:
            if not paragraph.strip():
                continue
            docs = [paragraph]
            if tokenizer(f"{title}\n{paragraph}") > TARGET_TOKENS:
                docs = token_windows(paragraph, TARGET_TOKENS - tokenizer(title) - 4, tokenizer)
            for paragraph_part in docs:
                piece = f"{title}\n{paragraph_part}"
                if tokenizer(piece) > TARGET_TOKENS:
                    raise ValueError("Chunk packing exceeded its token budget.")
                combined = f"{current}\n\n{piece}"
                if current and (citation != block.citation or tokenizer(combined) > TARGET_TOKENS):
                    assert citation is not None
                    output.append((current, citation))
                    current = ""
                current = f"{current}\n\n{piece}" if current else piece
                citation = block.citation
    if current and citation is not None:
        output.append((current, citation))
    return output


PUBLICATION_FILTER = """
  m.entry->>'approval' = 'APPROVED' AND m.entry->>'visibility' = 'PUBLIC'
  AND m.entry->>'audience' = 'CITIZEN' AND m.entry->>'status' = 'ACTIVE'
  AND m.entry->>'verification' IN ('OFFICIAL','OFFICIAL_BUT_RECHECK','GENERAL_GUIDANCE')
  AND (m.entry->>'valid_from' IS NULL
       OR m.entry->>'valid_from' <= (now() AT TIME ZONE 'Asia/Hebron')::date::text)
  AND (m.entry->>'valid_until' IS NULL
       OR m.entry->>'valid_until' > (now() AT TIME ZONE 'Asia/Hebron')::date::text)
"""
