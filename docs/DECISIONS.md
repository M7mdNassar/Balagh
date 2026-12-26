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

## D3–D4 decisions

- Use a bounded reconciliation scan for SRS §12.3's post-commit enqueue gap. The webhook's post-commit insert and the worker converge on one stable job per submitted image. PostgreSQL deduplicates both paths.
- Use deterministic draft clarification in this slice, with at most two non-location rounds and one location clarification. SRS §8.2 reserves pre-submission AI calls for Arabic ASR. Treat unsupported or unresolved written location as unverified, without assigning coordinates.
- Start with deterministic ASR/VLM adapters and use the same job and intake paths in tests. Hosted providers require approved models, credentials, data terms and usage caps. Source audio retention is disabled pending municipal policy.
- Use an event-instance key for each transactional notification. Persist attempts and provider message IDs when available. The job stores a municipality-scoped citizen reference. Report alerts require the citizen to own that report, and the worker reads the reference from the report. The accepted-send/unknown-result window remains at-least-once.
- Keep private upload intent records until a photo links to its draft or overdue cleanup succeeds. Committed attachments leave the draft retention path. Retention uses the Storage API for object deletion and records PostgreSQL state separately.

## D5–D6 decisions

- Keep focused staff review on the existing role and ownership rules. Assigned employees can dismiss routine suggestions. Heads and administrators decide critical suggestions and apply eligible category or priority changes. A human status transition, reassignment, or duplicate confirmation remains a separate workflow.
- Use PostgreSQL analysis, job and agent-run records for durability. LangGraph coordinates independent branches. The application validates outputs and publishes atomically after the graph completes. Successful branches are reused, and no external tracing receives report inputs.
- Staff cookies and CSRF tokens use the same-origin web interface. Local Vite proxies the API, and staging requires a single HTTPS staff origin. Staff media authorization remains per request. The 0021 candidate supersedes the original 60-second signed URL handoff with a same-origin streaming endpoint.
- Use deterministic model fixtures until a hosted provider and data-handling policy are approved. Keep retrieval, geocoding and knowledge enrichment in their own slices.

## Pilot deployment decisions

- Serve the built React app and FastAPI from the same Render Free web service. Run the separate worker on the operator's Mac through a manually started LaunchAgent. Staff cookies and CSRF keep the existing same-origin rules. Intake commits while the Mac is offline. References and other queued jobs may be delayed.
- Keep the migration owner in the operator environment. Alembic creates passwordless API and worker groups with separate grants and RLS policies. Operators provision logins with one group each. Use separate server-only Storage keys for Render and the Mac.

## Citizen tracking and knowledge retrieval decisions

- Keep the citizen session separate from staff authentication. Mint a hashed,
  short-lived, single-use exchange from the verified Telegram chat. Carry the
  secret in a URL fragment and exchange it for an HTTPS-only cookie.
- Keep the official report workflow, notifications and analysis queues.
  Citizen Q&A has its own recoverable queue and approved public source versions.
  Fuse the top 20 exact cosine candidates and Arabic full-text candidates using
  reciprocal rank fusion with k=60. Reuse the small pilot index and keep the
  owner-approved publication registry in the municipality’s existing app config.
  This keeps the rollout on revision 0008. The Worker checks publication
  restrictions on retrieval and before sending cached answers.
- Run Groq transcription on the API while it prepares a voice draft for citizen
  confirmation. Run image and report analysis and Q&A on the Mac. Load a single
  pinned E5 encoder on the Mac and keep provider-dependent processing isolated
  from receipt delivery. Staff own all official state changes.

## Integrated release candidate decisions

Implemented locally pending release review, SRS §§4.7–4.8 and 8.10–8.12.

- Store immutable managed versions and durable indexing state together in
  `knowledge_editions`. The edition is the job. An explicit administrator
  approval releases it for worker indexing. Reuse the existing chunk index
  and keep registry-based publications independent. Withdrawal immediately
  excludes an edition. Removal archives it for audit. Permanent erasure needs
  an approved retention policy. Only the latest retired version can reactivate.
- Keep one replaceable ten-minute search per staff account. Return cited
  source excerpts and abstain on insufficient evidence. Recheck current
  scope on delivery. A replacement invalidates older claims. The initial extractive-only
  decision is amended for #30 below.
- Keep deterministic duplicate ranking available while the Mac sleeps.
  The report embedding row records queued work and the last scan. Recompute
  visible candidates under current permissions before a human decision.
  Store rejected pairs in the existing suggestion decision history.
- Select from seven fixed bilingual analytics tools. Limit requests to one
  year and compare with an equal preceding cohort. Use SQL in an isolated
  read-only transaction. Audit requests and summary counts separately from
  query execution. Omit named employee rows from CSV. Restrict feedback
  analysis to aggregate counts, ratings and simple keyword mentions.
- Keep the current web stack. Bundle two pinned font packages so the
  bilingual site can render without a third-party font request.

## Accepted for #30 · Jenin pilot · 13 December 2026

The owner approved nine reviewed sources as **unofficial guidance** for
all active Jenin staff, including hosted use. A missing department alone
does not confer access. Only operator-published INTERNAL editions bearing
the approved pack digest have this scope. No official policy or department
assignment is inferred from draft metadata. Ordinary department content
stays local. Only the question and matching approved guidance may go to
Groq for staff answers. Do not enter personal data or case details.
The owner separately approved speech, vision, advisory analysis and public
Q&A. Model availability does not authorize other data or tools.

## Accepted Phase 1 decisions · 14 December 2026

- SRS Table 3.1 allows assigned employees to request information. Table 5.2
  only specifies pre-assignment requests. Preserve SUBMITTED on those replies.
  For assigned ACCEPTED or IN_PROGRESS work, restore the previous state from
  history under the report lock, retain the employee and pause only the
  resolution clock. The existing audited notification transaction applies.
- Separate the approval to run duplicate scans from approval to close
  unanswered reports. The latter defaults off even when workflow is active.
  This protects existing pilot records during rollout while keeping the
  seven-day default and the SRS no-response behavior available by opt-in.
- The two-second webhook target applies to intake. Readiness gets a separate
  five-second deadline for a single version read with connection timing.

## Phase 2 implementation decisions · pending review

- The browser uses native print-to-PDF for Arabic shaping and selection.
  A separate print projection excludes citizen text and identifying fields.
  Lazy PDF.js is the only new direct dependency. It runs on the importing
  administrator's device so original PDFs stay outside API and worker storage.
- Use the existing constrained analytics tools and municipal category catalog.
  An explicit relative period replaces the form dates and appears in results.
  Conflicting or unsupported filters cause refusal.
- Keep policy comparison extractive. The worker uses actual triage and
  priority outputs to retrieve passages locally. The review screen shows
  source text alongside suggestions. No new hosted processing of internal
  documents is authorized.
- Revision 0019 adds ARCHIVED and limited notification privileges. Previously
  the API could insert and check idempotency keys only. Keep payloads,
  recipient IDs, delivery tokens and attempt logs outside the API projection.

## Completion decisions · implemented locally, pending rollout

- Keep the existing queues and use an additive execution ledger for FR-48,
  FR-59 and NFR-17. A request cap is enforceable across Render and Mac
  without a separate service. Provider prices, audio billing and missing
  token counts make an inferred currency total unreliable. Review actual
  spend with the provider. Preserve the existing allowance until the
  administrator explicitly sets a cap. Zero blocks hosted inference.
- Limit staff generation to matching operator-approved guidance. Ordinary
  departmental evidence remains local. Existing document editions and
  embeddings are retained. Keep the report analysis switch separate from
  the advisory feature controls.
- Preserve owner control of FR-25. Do not activate automatic NO_RESPONSE
  closure. An expired response deadline is never approval to close.
- Keep the existing manually deployed Render web service and manually
  controlled Mac worker. The repository blueprint documents the web
  service only. Never sync it over existing managed resources.

## Telegram and RAG latency · local candidate, pending acceptance

Use the official psycopg pool package to reuse sessions without another
service. Each runtime can open up to four pooled sessions, starting at zero,
with 16 queued waiters and a five-second checkout timeout. This budget is
per process and excludes other connections. Review Supabase session capacity
before scaling replicas. Keep one citizen generation loop until measured
queue contention and the provider quota support increasing concurrency.
Consider LISTEN/NOTIFY only if poll cost or latency warrants a persistent
listener and session-mode delivery and reconnect behavior have been proven.
Keep the durable queue authoritative.

## Pending decisions

| Question | Impact and decision point |
| --- | --- |
| Can other internal sources be sent to a provider? | Require separate explicit review of content, audience and hosted use. |
| Can the PDF be published? | Keep the exact privately supplied local copy ignored until the owner authorizes distribution. |

## Proposed final integration · 15 December 2026

- Keep the API and Mac worker on separate restricted logins. Reuse one bounded
  pool in the API process across intake, staff and tracking. Analytics releases
  the first actor transaction before its read-only query, then rechecks the
  same actor and scope before the audited response.
- Keep the three-photo citizen limit across intake and requested supplements.
  An accepted photo is linked immediately, recorded as INFO_PROVIDED with
  image position and remains part of the report. Text or a pin completes the
  request. Staff evidence keeps its separate before/after positions.
- Queue a generic QUESTION_FAILED notification in the transaction that
  finalizes a failed answer or recovers an expired final lease. Deduplicate
  by question ID. Neither question nor answer text belongs in that job.
  Telegram delivery remains at least once following ambiguous network failure.
- Count receipts and recorded resolutions on their own Asia/Hebron dates.
  Resolution flow can include reports received outside the selected period.
  Workload and compliance still refer to the receipt cohort and current scope.

## Telegram Mini App · Local candidate

Owner requested implementation in [#55](https://github.com/M7mdNassar/Balagh/issues/55).
Local implementation approved. Pilot activation and retention pending owner review.

SRS v3.5 §§4.1, 4.4, 11.1 and 13, FR-1–17 and FR-37–39 place citizen
onboarding in private Telegram chat and reserve website login for a short-lived
single-use token. The Mini App is listed as future work. Extend the trusted
Telegram path for this entry only. Preserve account creation through the
validated webhook and require a signed, fresh, single-use Mini App launch
for an existing account. Keep the existing website exchange unchanged.
Use a five-minute assertion freshness window, 30 seconds of clock tolerance
and a separate two-hour session. Reopening is required if the session
or launch receipt is lost.

Keep one authoritative draft across channels. Reuse current chat commands
for fallback. Store a successful Mini App public answer for ten minutes of
owner-visible access so citizens can read it in the app even when Telegram
delivery finishes between polls. Physical cleanup depends on worker availability.
No permanent answer history is introduced. Disable the feature by default.
No subscription or new hosting service is part of this change.
