# Architecture

The running application exposes `GET /api/v1/health` and an optional secret-validated Telegram intake endpoint. Staff sign in through FastAPI and use a same-origin React review interface. A separate worker consumes durable VLM, report analysis, and notification jobs when processing is enabled. The diagram describes the **target pilot** from SRS §§7–12. Arrows show trusted communication boundaries.

```mermaid
flowchart LR
    Citizen --> Telegram
    Telegram -->|validated webhook| API[FastAPI modular monolith]
    Browser[Citizen or staff browser] --> Web[React and Vite]
    Web --> API
    API --> DB[(Supabase PostgreSQL and pgvector)]
    API --> Storage[Private Storage]
    DB <--> Worker[Same backend package, separate worker]
    Worker --> Graph[LangGraph report analysis]
    Graph --> Providers[Approved AI provider adapters]
    Worker --> Providers
    Worker --> Telegram
    API -->|draft ASR| Providers
```

**Identity and workflow.** FastAPI owns staff sessions and citizen website token exchange. One backend permission rule evaluates role, municipality, department, assignment and ownership as applicable. The Telegram module verifies the webhook secret, deduplicates updates and persists conversation state. Trusted in-process services derive citizen identity and issue reports/tokens. Report assignment is separate from its eight-state lifecycle. Private media access uses authorized short-lived signed URLs. Browser bundles contain public API configuration only.

**Domain boundaries.** Start with SRS Table 7.1 when adding a domain. Route handlers validate input and delegate to services. Services enforce rules and use repositories for persistence. Separate identity, reports/workflow/assignments, media, Telegram/notifications, knowledge, analytics and audit as implementation reaches each. Create modules when they own working behavior.

**Processing.** The Telegram draft interaction transcribes Arabic voice with citizen confirmation or text fallback. Confirmation commits the report, initial history, attachment metadata, draft closure and citizen reference notification in one transaction. Optional image jobs are enqueued after commit and reconciled from committed image attachments if the first enqueue is interrupted. Both paths use the same database uniqueness rules. PostgreSQL holds jobs and attempt history. The worker claims short leases, fences result writes, and retries transient failures. Telegram delivery is at-least-once, with a possible duplicate if a send succeeds before its outcome is recorded.

**AI and data access.** LangGraph fans out triage, priority, and deterministic location checks on a committed report snapshot. PostgreSQL agent runs resume successful branches after retries, and publishing stores suggestions separately from official report fields. Staff decisions go through the scoped FastAPI service in an audited transaction. Replaceable ASR, vision, LLM and embedding adapters own provider I/O. Humans approve operational decisions and duplicate links. Embedding outages retain deterministic duplicate retrieval. In citizen Q&A, filter to the municipality's active approved PUBLIC sources before retrieval; cite the source or state that verified information is unavailable. Keep INTERNAL documents, report details and operational tools outside this path. Staff RAG and analytics use the caller's permissions. The citizen Q&A state is separate from the report draft.

**Storage and deployment.** Supabase PostgreSQL stores reports, jobs, and audit history. Private Storage holds media. Alembic owns schema evolution. The approved [pilot layout](PRODUCTION_PILOT.md) serves React and FastAPI from one Render Free web service. The worker runs on the operator's Mac with its own login and resumes due work from PostgreSQL when the Mac comes back online. Public
knowledge uses pgvector with pinned, locally generated 384-dimensional
embeddings. The separate citizen question queue persists attempts and leases.
A cached answer is reused for delivery retries while its sources remain active.
The web runtime can enqueue questions; the worker can read public active
knowledge; indexing uses an explicitly authorized operator connection.
