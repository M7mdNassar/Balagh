# Two-week implementation roadmap

SRS §16 defines ten working days for a small team building a demonstration pilot. The table records the original sequence. See [progress](PROGRESS.md) for implemented batches and remaining live acceptance checks. Each milestone needs scenario tests, code review, migration review and mentor sign-off.

| Days and milestone | Work in dependency order | Demonstration and external dependencies |
| --- | --- | --- |
| D1–D2 · M1 Foundation | Establish repository and CI; determine database baseline, review migrations and private media storage; add staff authentication and RBAC; validate Telegram identity/webhook; persist drafts and report CRUD. | A citizen submits a text report on staging and receives its reference. Requires authorized Supabase inspection, Telegram bot credentials and staging HTTPS. The table permits text or voice; voice verification follows the D3–D4 adapter. |
| D3–D4 · Durable processing | Add transactional citizen notification jobs, post-commit AI jobs, worker claiming/retry, idempotency and recovery. Integrate Arabic ASR and image descriptions. | Demonstrate confirmed or edited speech, image processing and restart recovery. Requires durable storage, provider access and bounded failure tests, including the post-commit enqueue gap. |
| D5–D6 · M2 Agent workflow | Add LangGraph triage, priority and location steps; persist run records and structured suggestions; provide staff review. | Show staff-visible suggestions and that a provider outage preserves reports. Depends on the D3–D4 worker, external LLM access and staff authorization. |
| D7–D8 · M3 Retrieval | Ingest and version approved documents, enforce visibility before hybrid retrieval, add separate Telegram public Q&A and staff RAG, then duplicate retrieval and review. | Cited PUBLIC answers, INTERNAL access denial and staff-confirmed duplicate candidates. Requires municipal documents with approved access labels, embeddings and pgvector. |
| D9–D10 · M4 Completion and hardening | Integrate scoped read-only analytics, dashboards and exports; complete authorization, end-to-end and recovery tests, deployment configuration, operational notes and demo. | Walk through deployed citizen, staff, RAG, analytics and recovery scenarios. Depends on staging services, provider quotas, mentor review and deployment approval. |

## Phase 2 review gate

Maps landed in #36. The remaining review batch covers M2 policy evidence
(#18), M3 document intake and citations (#25, #30), and M4 reporting,
analytics and operational recovery (#29, #32). Verify the scoped synthetic
scenarios in [progress](PROGRESS.md), then coordinate the
[0019 cutover](PRODUCTION_PILOT.md#phase-2-cutover-to-0019). Keep the issues
open through review and owner acceptance.

SRS §15.2.1/Table 15.1 contains stale scenario numbers. Map by scenario description as well as FR identifier. In particular, delivery failure is E2E-20; E2E-17/18 cover citizen Q&A isolation. Retain negative authorization, provider outage, restart and deduplication tests at the stages that introduce those behaviors. The final gate includes all functional requirements, security acceptance, deployment drills and mentor sign-off.
