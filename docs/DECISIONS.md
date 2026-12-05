# Decision index

SRS §7.7, Table 7.2 is authoritative for ADR-01 through ADR-19. Keep these identifiers when adding implementation notes. Grouped entries below retain the individual decision and rationale.

| SRS ID | Decision and reason |
| --- | --- |
| 01 | A modular monolith keeps the pilot deployable as one backend codebase. |
| 02 | FastAPI manages both citizen and staff authentication under one authority. |
| 03 | Ready-made external AI providers keep training and model hosting outside the pilot. |
| 04 | Humans decide whether to apply AI suggestions so model errors cannot mutate municipal state. |
| 05 | Citizen review of Arabic ASR preserves the citizen's intended report text. |
| 06 | Commit before optional processing so provider failure preserves the report. |
| 07 | A transactional notification job gives Telegram delivery durable retries. |
| 08 | Pilot one municipality while retaining municipality scope for future expansion. |
| 09 | Persist conversation state so bot drafts survive restarts. |
| 10 | Derive staff permissions from role, department and assignment in one rule. |
| 11 | Track assignment separately from the eight statuses to preserve lifecycle semantics. |
| 12 | LangGraph coordinates specialized agents and their dependencies. |
| 13 | A separate worker executes PostgreSQL-backed AI jobs with crash recovery. |
| 14 | pgvector keeps embeddings alongside records in PostgreSQL. |
| 15 | Hybrid retrieval combines dense, lexical and metadata signals with reciprocal rank fusion. |
| 16 | Predefined read-only analytics tools constrain data and actions to authorized queries. |
| 17 | Combine deterministic and semantic duplicate retrieval; staff confirm the relationship. |
| 18 | Version and cite knowledge sources so answers can be traced to active municipal material. |
| 19 | One transition rule enforces lifecycle permissions and valid status changes. |

**Accepted local decision.** [ADR-020 — Alembic migration ownership](adr/020-alembic-migrations.md) resolves the relationship between the Supabase project layout and SRS §9.5.

The owner approved a fresh baseline after a read-only PostgreSQL 17.12 inventory found no Balagh objects or migration history. Revision `0001` uses municipality-scoped foreign keys and the existing `public` schema with RLS enabled and browser-role grants revoked. The migration records operator attribution before commit. See the [migration guide](../supabase/README.md) for the rollback boundary and local verification commands.

## Pending decisions

| Question | Impact, proposed approach and decision point |
| --- | --- |
| Should the draft assistant call an AI provider? | §§6.8 and 8.4.9 describe assisted prompts; §8.2 reserves pre-submission AI for Arabic ASR. Use deterministic prompts for the initial intake proposal. Ask the owner before implementing the ambiguous behavior. Preserve two non-location rounds and one separate deterministic location prompt. |
| How should a missing post-commit AI enqueue be recovered? | §12.3 creates jobs after commit. A crash between commit and enqueue can strand a report. During D3–D4 review a PostgreSQL reconciliation step using the expected job's idempotency key, then test an interruption in that gap. |
| Can the PDF be published? | Keep the exact privately supplied local copy ignored until the owner authorizes distribution. |
