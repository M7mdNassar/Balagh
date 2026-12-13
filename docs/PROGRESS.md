# Progress

**Production rollout, 7 December 2026** — Supabase is at Alembic `0006` with
`0005` and `0006` upgrade audit records verified. The owner approved these two
migrations without a fresh backup. The Mac worker uses a manual LaunchAgent and
is stopped. The local launchd fixture verified no startup on load, manual start,
status, duplicate-start protection, and stop. Manual Render deployment and
signed-in browser verification remain pending. Keep staff workflow and hosted AI
disabled for the first deployment.

**Production pilot reliability and staff workflow** —
[Issue #17](https://github.com/M7mdNassar/Balagh/issues/17) covers the restricted
staff detail fix in `0005`, immediate Telegram references, queue health and
request timings, a supervised Mac worker, and staff read-error recovery.
The separate `0006` slice adds authorized staff assignment and status changes,
audited history, and durable citizen status notifications. The feature flag
defaults off until the data and worker release are approved. Local Chrome
fixtures exercised 360 px and desktop queues, detail retry and a staff action.
A synthetic PostgreSQL 17 archive restored report and attachment metadata. A
separately copied fixture object matched the restored attachment checksum.
Production backup, rollout, and signed-in browser smoke tests remain
approval-gated. Hosted AI remains disabled.

**Production pilot preparation** — [Issue #17](https://github.com/M7mdNassar/Balagh/issues/17)
covers packaging, separate database access roles, bootstrap, and Telegram
cutover. The active Render Free and Mac worker layout is in the
[pilot runbook](PRODUCTION_PILOT.md). The disposable PostgreSQL 17 rehearsal
exercised upgrade and rollback of `0004`, distinct runtime logins, report
submission, reference delivery, staff review, and privilege denials. The Linux
container built and served React through FastAPI. The worker started and stopped
cleanly in the container. Remote inspection, migration, deployment, and webhook
configuration await separate owner approval.

**D5–D6 · Agent workflow and staff review** — The local-first work is tracked on
the [Balagh Project](https://github.com/users/M7mdNassar/projects/2) in
[#9 staff authorization](https://github.com/M7mdNassar/Balagh/issues/9),
[#10 durable analysis](https://github.com/M7mdNassar/Balagh/issues/10),
[#11 suggestion decisions](https://github.com/M7mdNassar/Balagh/issues/11), and
[#12 staff UI](https://github.com/M7mdNassar/Balagh/issues/12). The D3–D4
implementation and PostgreSQL CI are integrated through
[PR #6](https://github.com/M7mdNassar/Balagh/pull/6) and
[PR #8](https://github.com/M7mdNassar/Balagh/pull/8).

| Area | Status |
| --- | --- |
| Database | Alembic `0003` extends the durable queue with versioned report analysis, per-agent results, suggestions and append-only decisions. |
| Runtime | Staff sessions and scoped report reads are available. The local fixture worker builds versioned triage, priority and location results. Staff decisions go through permission checks and an audited transaction. |
| Web | Arabic RTL staff login, queue, report review, analysis history and suggestion actions are available. Private media URLs are signed after report and attachment authorization. |
| Verification | The local Chrome rehearsal covered keyboard navigation, login, scoped queue, apply and dismiss, partial analysis, direct URL denial and logout. All 21 backend tests passed in CI mode on disposable PostgreSQL 17.12. Ruff, mypy, frontend lint, type checking, and build passed. |
| Staging gate | Hosted providers, real media, and staging migration and deployment still require separate authorization. M1's Telegram staging demonstration remains pending. |

See the [backend guide](../backend/README.md) for test commands, the retry
operator command, and staging checks. The [decision record](DECISIONS.md) covers authorization, durability and provider gates. D7–D8 starts only after its own approval.

### Citizen lifecycle, Groq adapters and public knowledge (issue 21)

The feature branch adds Telegram-issued citizen tracking, feedback and reopen
requests, private before/after evidence and municipality-scoped staff
administration. It also adds routed Arabic staff/citizen views and short-lived
query caching. Citizen report commits and receipts remain independent of Groq.
AI adapters default off. Public-only knowledge uses a separate durable question
queue, a pinned local E5 encoder and versioned pgvector chunks. See the
[production pilot runbook](PRODUCTION_PILOT.md#citizen-lifecycle-and-groq-rollout)
for activation order, manifest rules, and live verification still to perform.

Local verification used PostgreSQL 17.12 with pgvector 0.8.2 and restricted
runtime logins. The 30-test regression run and subsequent targeted checks
passed. The pinned encoder indexed synthetic Arabic Markdown into a
384-dimensional vector, skipped unchanged content and withdrew the source.
Frontend lint, TypeScript, the production bundle and the localhost desktop
and mobile Chrome smoke checks passed. Issue 21 remains in progress for
publication and the approved Production rollout.

### Jenin knowledge publication (issue 23)

Published reviewed citizen-facing excerpts of the seven Jenin documents to
Supabase Production at Alembic 0008. Verified 27 normalized 384-dimensional
chunks and Arabic retrieval of water, building and report-follow-up context
through the restricted worker login. Configuration files stay local. The
publication registry excludes volatile figures, unconfirmed emergency details,
the unavailable community guide and hypothetical report statuses. The focused
disposable PostgreSQL check covers source scope, expiry, answer citations and
queue recovery using a mocked provider. Live Groq and Render verification
remain owner-operated.

### Incremental release after PR 24

Local work starts from merged 0721ae7. Issue 17 adds a release header, private
startup hints, report creation auditing (0009), notification wording, disabled
vision cancellation and session cache cleanup. Issue 18 requires an explicit
timezone-aware REPORT_ANALYSIS_FROM on both runtimes before hosted analysis.
These are candidate changes, separate from the last observed live revision 0008.

Issue 25 adds a ten-minute question input mode, durable sanitized outcomes,
source section/version citations and expiry checks. The new worker requires
0010 for Q&A. No change to the seven existing publications is required.

Issue 26 adds Arabic and English message resources, explicit Telegram language
selection (0011), reusable web language switching and translated catalog labels.

Issue 27 adds a bilingual service landing page, an original neighbourhood
illustration, self-hosted Arabic and Latin type, service-aware Telegram deep
links and improved personal tracking.

Issue 28 adds role-scoped work summaries, live attention queues, mapped
pre-assignment review, filters, sorting, assignment details and internal
notes (0012). The alert list is derived from current report state.

Issue 29 adds category mappings and targets, staff role changes, department
editing, municipality analysis opt-in, audit event summaries and Worker queue
samples. Revision 0013 adds narrowly scoped grants and the Worker sample table.
