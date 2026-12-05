# Architecture

The database baseline supplies the persistence schema. The running scaffold exposes `GET /api/v1/health`, an idle worker and a static React placeholder. The diagram describes the **target pilot** from SRS §§7–12. Arrows show trusted communication boundaries.

```mermaid
flowchart LR
    Citizen --> Telegram
    Telegram -->|validated webhook| API[FastAPI modular monolith]
    Browser[Citizen or staff browser] --> Web[React and Vite]
    Web --> API
    API --> DB[(Supabase PostgreSQL and pgvector)]
    API --> Storage[Private Storage]
    DB <--> Worker[Same backend package, separate worker]
    Worker --> Providers[External AI providers]
    Worker --> Telegram
    API -->|draft ASR| Providers
```

**Identity and workflow.** FastAPI owns staff sessions and citizen website token exchange. One backend permission rule evaluates role, municipality, department, assignment and ownership as applicable. The Telegram module verifies the webhook secret, deduplicates updates and persists conversation state. Trusted in-process services derive citizen identity and issue reports/tokens. Report assignment is separate from its eight-state lifecycle. Private media access uses authorized short-lived signed URLs. Browser bundles contain public API configuration only.

**Domain boundaries.** Start with SRS Table 7.1 when adding a domain. Route handlers validate input and delegate to services. Services enforce rules and use repositories for persistence. Separate identity, reports/workflow/assignments, media, Telegram/notifications, knowledge, analytics and audit as implementation reaches each. Create modules when they own working behavior.

**Processing.** Confirm or edit Arabic ASR in the draft, with text fallback. Commit the report before optional analysis. The worker will claim durable PostgreSQL AI jobs with leases, idempotency keys and bounded retries. The notification job is written in the same transaction as its triggering change. Failed delivery leaves the business change intact. SRS §12.3 leaves a post-commit enqueue crash window. The proposed reconciliation is recorded in [decisions](DECISIONS.md).

**AI and data access.** LangGraph orchestrates specialized agents using authorized read-only inputs and validated structured outputs. Replaceable ASR, vision, LLM and embedding adapters own provider I/O. Humans approve operational decisions and duplicate links. Embedding outages retain deterministic duplicate retrieval. In citizen Q&A, filter to the municipality's active approved PUBLIC sources before retrieval; cite the source or state that verified information is unavailable. Keep INTERNAL documents, report details and operational tools outside this path. Staff RAG and analytics use the caller's permissions. The citizen Q&A state is separate from the report draft.

**Storage and deployment.** One PostgreSQL database stores municipal records, jobs, audit and vectors; private Storage holds media. Alembic owns schema evolution. Render web, static site and worker are eventual deployment targets. The scaffold has no deployment configuration or external service dependency.
