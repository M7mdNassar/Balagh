# Balagh completion roadmap

## Phase 1 — Functional Completion & AI Readiness

Use the merged pilot as the baseline. Keep the [existing Board](https://github.com/users/M7mdNassar/projects/2)
items in progress through acceptance. The local review candidate adds AI
accounting and administration, failure visibility, public rejection reasons,
assignment history, deadlines, escalation and period reports. See
[progress](PROGRESS.md) for what has actually been exercised.

| SRS v3.5 | Existing issue | Required evidence across both phases |
| --- | --- | --- |
| FR-1–17 | #26, #18, #25 | Arabic and English bot, cancellation, correction, explicit confirmation, voice transcript, private photos, location clarification, one reference despite duplicate delivery. Q&A preserves an unfinished report. |
| FR-18–31 | #27, #28, #31 | Eight-state history, paused deadlines, explicit assignment and reassignment, evidence, head verification or return, safe rejection, controlled reopen and confirmed duplicate link. **FR-25 is an owner exception. Keep automatic closure disabled.** |
| FR-32–36 | #17, #29 | Transactional notifications survive worker interruption. Bounded failures reach administrator review. Recovery and archive are audited. |
| FR-37–39 | #27 | The citizen sees only their reports through a single-use link, correct tracking timeline, follow-up, resolution and feedback. |
| FR-40–44 | #28, #31 | Role-specific queues and maps, critical and overdue display, advice with evidence, applied and dismissed suggestions, notes and verification. |
| FR-45–50 | #29 | Accounts, department mappings, service targets and AI controls enforce authority, validation, concurrency checks and audit. No secrets in UI. |
| FR-51–54 | #32 | Scoped bilingual queries, statistical definitions, refusals and audit. Compare maps, filtered exports and weekly/monthly management summaries with the same scoped dataset. |
| FR-55–58 | #25, #30 | Edition validation, PDF text preview, version, durable indexing, failure and retry, activation, retirement and logical archival. Recheck grants, dates, citations, revocation and abstention. |
| FR-59–64 | #18, #25, #30, #31 | Model-specific attempts and references, invalid output handling, independent retries, new analysis versions, local duplicate ranking and policy retrieval. Human review controls every official change. |

## Phase 2 — Production Activation & Final Acceptance

After review, owner approval and merge, follow [connected acceptance on 0021](PRODUCTION_PILOT.md#connected-acceptance-on-0021).
Record deployment identity, configuration, effective enablement and a dated
outcome per row. Reuse still-applicable synthetic evidence for rare failure
paths. Live acceptance uses only approved synthetic inputs. A configured
model, a heartbeat and a successful provider call are distinct observations.

For §§12–15 record applicable role and privacy checks, recovery evidence,
measured service targets, accessibility, resource limits, residual risks and
owner/mentor sign-off. Pending or failed cases stay open. A signed FR-25
exception must remain visible in acceptance. Record any other deviation
instead of treating it as a pass.

## Original ten-day sequence (historical)

SRS §16 defines ten working days for a small team building a demonstration pilot. The table records the original sequence. See [progress](PROGRESS.md) for implemented batches and remaining live acceptance checks. Each milestone needs scenario tests, code review, migration review and mentor sign-off.

| Days and milestone | Work in dependency order | Demonstration and external dependencies |
| --- | --- | --- |
| D1–D2 · M1 Foundation | Establish repository and CI; determine database baseline, review migrations and private media storage; add staff authentication and RBAC; validate Telegram identity/webhook; persist drafts and report CRUD. | A citizen submits a text report on staging and receives its reference. Requires authorized Supabase inspection, Telegram bot credentials and staging HTTPS. The table permits text or voice; voice verification follows the D3–D4 adapter. |
| D3–D4 · Durable processing | Add transactional citizen notification jobs, post-commit AI jobs, worker claiming/retry, idempotency and recovery. Integrate Arabic ASR and image descriptions. | Demonstrate confirmed or edited speech, image processing and restart recovery. Requires durable storage, provider access and bounded failure tests, including the post-commit enqueue gap. |
| D5–D6 · M2 Agent workflow | Add LangGraph triage, priority and location steps; persist run records and structured suggestions; provide staff review. | Show staff-visible suggestions and that a provider outage preserves reports. Depends on the D3–D4 worker, external LLM access and staff authorization. |
| D7–D8 · M3 Retrieval | Ingest and version approved documents, enforce visibility before hybrid retrieval, add separate Telegram public Q&A and staff RAG, then duplicate retrieval and review. | Cited PUBLIC answers, INTERNAL access denial and staff-confirmed duplicate candidates. Requires municipal documents with approved access labels, embeddings and pgvector. |
| D9–D10 · M4 Completion and hardening | Integrate scoped read-only analytics, dashboards and exports; complete authorization, end-to-end and recovery tests, deployment configuration, operational notes and demo. | Walk through deployed citizen, staff, RAG, analytics and recovery scenarios. Depends on staging services, provider quotas, mentor review and deployment approval. |

SRS §15.2.1/Table 15.1 contains stale scenario numbers. Map by scenario description as well as FR identifier. In particular, delivery failure is E2E-20; E2E-17/18 cover citizen Q&A isolation. Retain negative authorization, provider outage, restart and deduplication tests at the stages that introduce those behaviors. The final gate includes all functional requirements, security acceptance, deployment drills and mentor sign-off.
