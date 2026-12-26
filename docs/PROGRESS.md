# Progress

**26 December 2026 · Telegram Mini App · Pilot database migrated**

[#55](https://github.com/M7mdNassar/Balagh/issues/55) · In Progress on
[Project 2](https://github.com/users/M7mdNassar/projects/2).
Branch `feature/55-telegram-mini-app`. SRS v3.5 FR-1–17, FR-37–39,
§11.1 and NFR-1–2, 7–9. See [screens and setup](TELEGRAM_MINI_APP.md).

Prepared PR summary — Add an Arabic-first Telegram Mini App served at
`/mini` for private bot citizens. Share the existing draft, media, confirmation,
tracking, information, feedback and question flows. Preserve the existing chat
fallback. Revision 0023 adds isolated, expiring sessions, draft input buffers
and temporary, owner-scoped results. Review the identity extension and answer
retention before activation. Feature flag defaults off.

All 76 backend tests passed in four groups with disposable PostgreSQL 17.
Ruff lint and formatting, mypy, frontend build, lint and seven frontend tests
passed. The initial first-party JS was about 87 kB gzip. A local headless
Chrome run with a simulated launch and real fixture API checked Arabic draft
resume, submission, English timeline, list, theme and question navigation
at widths of 320, 390 and 820 px. These checks do not establish production
latency. Docker Desktop had no running daemon for an image build.

Pushed the application in `f18073f`. Applied the owner-authorized pilot
upgrade from `0022` to `0023`. A fresh TLS connection confirmed one Alembic
head, one upgrade audit event, session RLS, policies, grants, new columns,
the question source constraint and expiry indexes. The previous API returned
HTTP 200 for health and 503 for readiness after migration. The worker was
stopped. Next, merge and deploy the matching release with the Mini App
enabled, verify readiness, start the matching worker, then configure BotFather
and test the private pilot on physical iOS and Android devices.

**20 December 2026 · README and team workflow · Local candidate**

[#52](https://github.com/M7mdNassar/Balagh/issues/52) · In Progress on
[Project 2](https://github.com/users/M7mdNassar/projects/2). The README
links to the website, groups features by audience and includes the slide 22 diagram.
[Contributing](../CONTRIBUTING.md) covers setup, branching and review.
Previewed the rendered overview locally. No runtime changes.

**20 December 2026 · Questions about service performance · Local candidate**

Prepared change for [#32](https://github.com/M7mdNassar/Balagh/issues/32),
In Progress on [Project 2](https://github.com/users/M7mdNassar/projects/2).
SRS §8.12. Separate direct questions from optional AI metric selection.
Clarify Arabic and English timing questions, Arabic dates and street lighting.
Show the calculation scope, sample sizes, comparison bars and a filtered
link to overdue reports. Keep staff confirmation and database calculations.

Five focused tests passed with disposable PostgreSQL 17 and simulated AI.
Ruff, targeted mypy, TypeScript, focused ESLint and Vite build passed.
Local browser checks with simulated responses passed in Arabic and English
at 390, 820 and 1366 px. No deployment or live provider verification.

**20 December 2026 · Staff decisions after AI review · Local candidate**

Prepared change for [#28](https://github.com/M7mdNassar/Balagh/issues/28),
In Progress on [Project 2](https://github.com/users/M7mdNassar/projects/2).
SRS FR-42 and §8.4.3. Clarify location checks, category routing and dismissal.
Keep decision reasons per suggestion and support audited manual priority
changes for authorized heads and administrators independently of AI.

Two focused PostgreSQL 17 integration tests, four frontend refresh checks,
Ruff, backend module types, TypeScript, focused ESLint and Vite build passed.
Chrome with a synthetic API exercised dismissal, independent notes, workflow
links, manual priority and employee restrictions. Layout checks covered
Arabic and English at 390, 820 and 1366 pixels. No migration or live rollout.

**19 December 2026 · Connected web workflows · Local candidate**

Prepared PR for [#28](https://github.com/M7mdNassar/Balagh/issues/28),
with #27, #29, #30 and #32 In Progress on
[Project 2](https://github.com/users/M7mdNassar/projects/2). SRS FR-40–44,
FR-51–54, FR-58, NFR-16–17. Add bilingual waiting, recovery and completion
feedback. Load optional staff sections on demand, protect pending decisions
and refresh dependent views without interrupting slow AI reads.

- The StaffPortal chunk fell from 111.51 to 52.27 kB before compression.
  The shared entry changed from 311.95 to 313.72 kB. Synthetic Chrome
  double taps produced one note write instead of two. One 4.9-second analysis
  refresh completed in two total reads including initial load, down from three.
- Eleven targeted backend cases passed on disposable PostgreSQL 17. Five
  frontend checks, TypeScript, ESLint and the Vite build passed. Delayed
  synthetic browser scenarios covered Arabic and English at 390, 820 and
  1366 pixels with one session read during staff navigation.
- The built SPA served by FastAPI exercised staff login, a synthetic
  Telegram submission, fixture analysis, human priority approval, workflow
  transition, analytics, administration, library and sign-out. PostgreSQL
  retained exactly one decision and the expected priority and status.
- No live provider calls, production settings, database changes or deployment.
  These are local functional results. Live quality and SRS percentile targets
  have not been measured on this release.

**19 December 2026 · Telegram navigation and latency · Local candidate**

[Issue #26](https://github.com/M7mdNassar/Balagh/issues/26) and
[issue #25](https://github.com/M7mdNassar/Balagh/issues/25) remain In Progress.
SRS §§4.1 and 4.1.1. Bilingual shortcuts explain reporting and service
questions. Citizens can resume a draft while awaiting a reply. The worker
rechecks the recipient and public sources before returning a saved answer.

A synthetic PostgreSQL 17 webhook sequence (start, help, ask, question,
new report, category, description, skip photos, location, confirm) went from
99 to 72 explicit database execution groups. This counts a pipeline as one
group and excludes implicit transaction control. It measures application
calls, not network time. Focused checks covered concurrent photos, editable
voice, rollback, stale controls, Q&A retries, source withdrawal and notification
bursts. Live Telegram, Supabase and Groq timings remain unmeasured.

**19 December 2026 · AI evidence and staff review · Local candidate**

[Issue #18](https://github.com/M7mdNassar/Balagh/issues/18) with #30 and #32.
SRS §§4.7–4.8 and 8.2–8.12. The queue separates proposed escalations from
official priority. Staff can compare current values, inspect enlarged photos
with captions and see incomplete work. Assistants deduplicate overlapping
passages and show permitted staff excerpts on abstention. Analytics separates
finished triage and priority runs from unfinished steps and recorded decisions.

Ten distinct targeted tests passed with synthetic inputs, disposable PostgreSQL
and simulated hosted providers. Chrome exercised the priority queue, report,
photo viewer, assistant and analytics with mock responses, including Arabic and
English layouts at 390, 820 and 1366 pixels. A separate real local E5 check
ranked the synthetic public water guide first and isolated the internal guide.
No live provider, deployment, settings, data or schema changes.

**19 December 2026 · Duplicate review · Local candidate**

[Issue #31](https://github.com/M7mdNassar/Balagh/issues/31) remains In Progress.
SRS §8.11. Prioritize corroborated matches and compare authorized excerpts,
dates, status, category and location in the staff panel. Flag semantic-only,
distant and possible repeat incidents. Keep human confirmation and dismissal.
Synthetic E5 checks showed high similarity even for different incidents.
Disposable PostgreSQL tests cover the Arabic fallback, semantic-only discovery,
location conflict, evidence privacy and decisions. Local Chrome checked the
expanded panel at 390, 820 and 1366 pixels in both languages. No production
changes or measured accuracy claims.

**18 December 2026 · Staff analytics · Local candidate**

[Issue #32](https://github.com/M7mdNassar/Balagh/issues/32) remains In Progress.
SRS §4.7. Added bilingual shortcuts, comparison of first review times with
sample sizes and optional Groq metric selection for compound questions.
Staff confirm metrics and filters before the existing scoped SQL tools run.
Five focused PostgreSQL/API and readiness checks passed with a mocked provider.
Chrome checked the confirmation flow and RTL/LTR widths 390, 820 and 1366
with synthetic responses. No live inference, migration or deployment performed.

**18 December 2026 · Telegram and AI review experience · Local candidate**

PR scope for `feature/17-pilot-ai-experience` from b375335 (merged PR #44).
Refs [#17](https://github.com/M7mdNassar/Balagh/issues/17), #18, #25, #26,
#28–30, In Progress on [Project 2](https://github.com/users/M7mdNassar/projects/2).
SRS §§4.1, 4.8–4.9, NFR-1, NFR-7–10 and NFR-16.

- Combined draft transitions with expiry renewal and moved attachments with
  initial history in one statement. Added best-effort media progress, verbatim
  transcript quoting, copyable references and formatted Telegram answers.
- Kept the same models and provider call count. Triage can return a bounded
  summary. Staff can compare suggestions with evidence, see uncertainty,
  follow citations and distinguish unavailable results from abstentions.
- Nine focused backend scenarios passed with synthetic inputs, including
  private-socket PostgreSQL 17. Two concurrent confirmation requests took
  21 and 25 ms locally with mock Telegram. This is not a production latency
  measurement. Previous live retrieval evidence applies to the earlier prompt.
- Isolated Chrome verified report review, staff guidance and monitoring at
  390, 820 and 1366 px in both languages. A pending-to-complete analysis used
  one suggestions request, refreshed caption metadata and fetched the successful
  image once. A simulated forbidden refresh hid stale actions. Targeted Ruff,
  mypy, ESLint, TypeScript and the Vite production build passed.
- Pending owner review and [connected acceptance](PRODUCTION_PILOT.md#connected-acceptance-on-0021).
  No changes to the live services, models, permissions, database or knowledge index.

**18 December 2026 · Citizen evidence and page width · Local candidate**

`fix/25-citizen-evidence-and-overflow` from 9535063. Refs
[#25](https://github.com/M7mdNassar/Balagh/issues/25), #27, #28 and #32.

- FR-55–58. Align colloquial complaint and water-outage phrasing with published
  headings for citizen lexical retrieval and matching literal evidence. Keep
  the original E5 and Groq inputs, tenant and publication checks. All 27 public
  chunks were eligible. Read-only retrieval and isolated generation produced
  five cited Arabic answers and one unsupported abstention. Two requests hit
  rate limits before successful retries. Six focused backend cases passed.
- NFR-16. Scope direction to the application and print portal. Published assets
  alone had no excess width in clean Chrome. A synthetic element at left
  -99999px reproduced the RTL window scroll on overview, queue and home.
  Check both window scroll extremes with and without that element. All eight
  routes at 390, 820 and 1366 pixels in both languages stayed at zero locally,
  with independent table scrolling. The original browser element is unconfirmed.
- Report reset is guidance only. The staff queue accepts a municipality-scoped
  start date. Existing history stays protected. No production writes, deployment,
  Worker start or index changes. Live Telegram and original browser checks remain.

**17 December 2026 · Pilot readiness · Local candidate**

[Audit and evidence](FINAL_PRODUCTION_READINESS.md) · `fix/17-production-readiness`
from 464f378. [#17](https://github.com/M7mdNassar/Balagh/issues/17), #18 and
#25–32 remain In Progress on [Project 2](https://github.com/users/M7mdNassar/projects/2).

- PR #42 was merged. Read-only checks found the matching Render release,
  health and readiness 200, Supabase 0021, private media, all 145 vectors,
  expected webhook and a stopped Mac Worker.
- Protected paused assignments and reopening, revoked replaced tracking
  sessions, paged citizen and library views, checked scope before hosted
  dispatch and added seven-day citizen outcomes. One fewer transaction
  in the synthetic citizen generation path. Production latency unmeasured.
- Ten distinct focused backend cases passed using local fixtures. Type and
  lint checks passed for affected code. Isolated Chrome verified bilingual
  layouts and recovery paths with simulated responses.
- Pending publication, owner deployment and manual start, then the two
  cited replies and one synthetic lifecycle in the [runbook](PRODUCTION_PILOT.md#connected-acceptance-on-0021).
  No Production changes, AI calls, migrations or re-indexing.

**16 December 2026 · Connected acceptance · Local fixes pending publication**

`fix/17-connected-acceptance` from `d406473`. Refs #17, #18, #25–#28 and #30
on [Balagh Project 2](https://github.com/users/M7mdNassar/projects/2).

- Production health identified d406473, readiness returned HTTP 200, and
  read-only checks found 0021, 7 public and 9 internal documents, 145 vectors,
  a private bucket and a recent Worker sample. Telegram's webhook matched.
  The existing Worker process predates the merge.
- Live acceptance failed for both questions despite successful provider
  receipts. Reproduced rejected list numbers and inexact quotations. Bound
  evidence selection to literal passages. The two synthetic questions returned
  two citations each with local E5, read-only Supabase retrieval and Groq.
  The employee API withheld the answer when its local sources were absent.
  A synthetic image returned a validated Arabic caption from the approved model.
- Fixed tracking session isolation and analysis blocked by paused vision.
  Made the website accessible from the Telegram main menu. Focused PostgreSQL
  and Chrome checks passed, including edited voice through human closure,
  scoped retrieval, citation checks, two citations in one chunk and expired-link
  handling. Targeted types and lint passed. No production writes or restart.
- Pending owner-controlled publication and live acceptance on the matching
  release. No historical jobs or execution records were changed.

**16 December 2026 · Telegram voice review and staff usability · Local verification**

`fix/26-voice-and-staff-ux` from `123bc85`. Refs #26, #28 and #30 on
[Balagh Project 2](https://github.com/users/M7mdNassar/projects/2), all In Progress.

- Voice corrections require fresh text confirmation before media and location.
  Five focused cases passed on disposable PostgreSQL 17 with fixture adapters,
  including cancellation, expiry, transcription failure, stale controls and
  concurrent final submissions. Targeted Ruff and mypy checks passed.
- Chrome reproduced three filter forms after two searches. Distinct form and
  map keys kept one toolbar through search, pagination, detail return and reset.
  Checked the attachment viewer, analytics and staff account search.
- Separated document list, preview and editor. Checked Arabic and English layouts
  at desktop and phone widths, Arabic tablet layout, employee access and privacy
  text, and draft import from TXT, Markdown and PDF in Chrome with synthetic
  responses. Frontend type check, targeted lint and both document tests passed.
- Pending live verification after review. No production or worker changes.

**15 December 2026 · Final integration candidate · Local acceptance**

PR draft for `feature/17-final-integration` based on `492cafd`.
Refs #17, #18, #25–#32 on [Balagh Project 2](https://github.com/users/M7mdNassar/projects/2).
All remain In Progress. SRS §§4–5 and §§11–15.

- Recover failed Q&A via the existing durable notification queue, distinguish
  analysis eligibility from worker health, reuse API connections, and keep
  identity stable across protected navigation. Keep municipal decisions human.
- Simplify Telegram navigation, integrate private attachments and requested
  evidence, separate administration and library tasks, and add scoped
  receipt/resolution trends and filtered report links.
- Verified locally with 15 distinct focused backend cases, including
  PostgreSQL 17 role checks, 0021 upgrade/downgrade and retained-data guard,
  notice delivery, media access, follow-up and analytics. Targeted Python
  and frontend type and lint checks passed. Synthetic Chrome checked staff
  navigation, gallery, management trends, language switching, mobile tracking,
  one identity request during navigation, transient identity failure and
  cross-tab session expiry. No full suite or performance benchmark.
- The Mac dependencies are synchronized. Worker imports succeeded and the
  manual service was stopped at handoff. Production migration, publication,
  Render deployment, Worker start and live acceptance remain owner-controlled.
  The historical missing-answer incident has no verified per-question trace.
  See the [cutover](PRODUCTION_PILOT.md#final-integration--0021-candidate).

**15 December 2026 · Telegram and citizen retrieval performance · Local review**

**Prepared PR** · Reduce Telegram menu and citizen Q&A latency on the
existing Render/Supabase/Mac architecture. Refs [#26](https://github.com/M7mdNassar/Balagh/issues/26)
and [#25](https://github.com/M7mdNassar/Balagh/issues/25), both In Progress.
SRS §§4.1, 12–13, NFR-1 and NFR-5. Branch `feature/26-telegram-rag-latency`
from merged #38. Commit `8ca355f` adds bounded runtime connection reuse,
menu SQL consolidation and timing through the response body. Commit
`7ca18bb` groups citizen queue operations, logs stages and reduces the
empty-poll sleep from 3 s to 500 ms. No schema or model changes.

16 distinct focused cases passed in local batches, including PostgreSQL 17
role access, rollback and reuse, concurrency, stale controls, edit fallback,
expired leases, missing citations and cached delivery after provider success.
Targeted Python types passed. One local TestClient sequence measured
20 ms first start, 5 ms warm start and 9 ms new-report response, using a
private socket and synthetic Telegram. A generated answer attempt used
nine transactions and the cached retry used three, with one mock model
call in total. No live measurements, load test or production changes.
Review the [acceptance steps](PRODUCTION_PILOT.md#validate-telegram-responsiveness)
after publication and owner-controlled rollout. The shorter polling interval
needs live pool and database monitoring before tuning concurrency.


**14 December 2026 · Completion candidate · Phase 1 local review**

**Prepared PR** · Municipal AI controls, operational visibility and staff
workflow completion. Refs [#18](https://github.com/M7mdNassar/Balagh/issues/18),
[#17](https://github.com/M7mdNassar/Balagh/issues/17), #25–#32.
Branch `feature/18-operational-completion` from merged #37 (`7c7a609`).
SRS §§4.2–4.9, 5, 9.5, 12–15. The additive 0020 revision and application
changes share hosted allowance across API and worker, retain attempt
references, expose scoped controls and fresh capabilities, and preserve
human decisions. Includes edition recovery visibility, critical escalation,
assignment history, service deadlines, safe public rejection outcomes and
scoped management periods. The previous ten-day deliverables are reused.

15 distinct focused backend cases passed across development batches using
synthetic fixtures and disposable PostgreSQL 17 where needed. Coverage
includes migration round trip, readiness, caps across both roles, access,
duplicate and image pauses, retries, public and internal sources, policy
evidence, staff workflow, management periods and closure switches.
Ten targeted Python files and seven changed TypeScript modules passed
type checks. No full suite, lint, build, benchmark, browser or live provider
exercise in this task.

| State | Evidence for this candidate |
| --- | --- |
| Implemented | Local commits `5b05dae` and `98d23ab`, migration and release instructions. |
| Configured | Templates and gates documented. Live settings and monthly allowance unconfirmed. |
| Deployed | No production action. Last documented database head 0018. Check current before any upgrade. |
| Enabled | No activation performed. Existing flags unverified. Automatic closure remains excluded. |
| Verified | Focused local checks only. Phase 2 [owner cutover and acceptance](PRODUCTION_PILOT.md#controlled-cutover-to-0020) pending review and approval. |


**14 December 2026 · Phase 2 after maps · #18, #25, #29, #30, #32**

Review candidate based on the merge of #36. Added filtered staff CSV,
print-to-PDF summaries, bilingual aggregate planning, local PDF text
import, authorized analysis evidence, citations and scoped operations.
Alembic 0019 is required for dead-letter recovery. The
[pilot cutover](PRODUCTION_PILOT.md#phase-2-cutover-to-0019) is pending.

Fifteen distinct focused backend checks passed across the batches with
synthetic fixtures, including PostgreSQL 17 revision round trip, scope,
withdrawal, provider failure, retries and archive. Two Node regressions,
changed-file lint, mypy, TypeScript and Vite build passed. Local Chrome
verified the summary PDF, omission of private text, spreadsheet protection,
Arabic and English extraction, blank and malformed PDF rejection and
the operations view. Live integration remains an owner acceptance step.

**14 December 2026 · [Phase 2A maps / #32](https://github.com/M7mdNassar/Balagh/issues/32)**
Added opt-in bilingual report maps for staff and citizen tracking and
filtered grid overlays for authorized analytics users. Three focused
PostgreSQL 17 tests passed for scope, ownership, filters and small-cell
suppression. Changed-file lint, types and web build passed. Local Chrome
used synthetic reports and intercepted tiles to check grouped links, zoom,
reset, Arabic/English, mobile layout, tile failure and referrer scope.
Live tile availability and deployment remain unverified. No migration or
worker changes. Filtered report CSV is the next separate deliverable.

**14 December 2026 · [Phase 1 / #17](https://github.com/M7mdNassar/Balagh/issues/17)**
The acceptance branch separates automatic closure from workflow scans, resumes
assigned work after information requests and bounds the readiness query.
Twelve distinct focused checks passed with local fixtures, including an end-to-end
PostgreSQL 17 workflow through reassignment, evidence, reopening and feedback.
Production inspection before cutover confirmed 0018 and the previous main
release. The worker was polling with workflow off. Owner deployment, manual
worker cutover and live acceptance remain pending. See the pilot runbook.

**13 December 2026 · [#30](https://github.com/M7mdNassar/Balagh/issues/30)**
Production Alembic 0018 and its upgrade audit are verified. Published nine
owner-authorized unofficial staff editions with 118 local E5 vectors.
The checksum covering seven public documents and 27 embeddings was unchanged.
An Arabic query with the restricted worker role returned separate public
and internal results. The Jenin analysis setting and private Mac flags are
enabled. The worker is stopped pending manual web deployment and startup.

Focused PostgreSQL tests covered publication, scoped staff answers, withdrawal,
public Q&A recovery, voice confirmation and correction. Synthetic Groq checks
covered staff and public answers, analysis, vision and speech. A local Chrome
fixture verified bilingual staff navigation and cited results. Live Render,
Telegram and signed-in staff acceptance remain with the owner.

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

### Integrated release candidate · 13 December 2026

The candidate is local. Production revision and live services were not
rechecked. The [existing Project](https://github.com/users/M7mdNassar/projects/2)
has Todo, In Progress and Done. The ten items below were verified In Progress.
Keep them open through review and the separate live acceptance gates.

| Phase | Review range ending at | Issue and change |
| --- | --- | --- |
| 1 | fix/17-release-readiness · 27664b1 | [17](https://github.com/M7mdNassar/Balagh/issues/17) and [18](https://github.com/M7mdNassar/Balagh/issues/18) · readiness, creation audit and provider boundary |
| 1 | feature/25-municipal-questions · d56e91c | [25](https://github.com/M7mdNassar/Balagh/issues/25) · question entry and cited delivery |
| 2 | feature/26-languages · 1d04b5d | [26](https://github.com/M7mdNassar/Balagh/issues/26) · bilingual menus and web language resources |
| 3 | feature/27-public-site · cec26e5 | [27](https://github.com/M7mdNassar/Balagh/issues/27) · public site and tracking |
| 4 | feature/28-staff-workspace · e7cd88c | [28](https://github.com/M7mdNassar/Balagh/issues/28) · scoped staff workspace |
| 5 | feature/29-administration · 4f15064 | [29](https://github.com/M7mdNassar/Balagh/issues/29) · municipal controls and queue samples |
| 6 | feature/30-knowledge-management · 007bea7 | [30](https://github.com/M7mdNassar/Balagh/issues/30) · reviewed indexing and library |
| 6 | feature/31-duplicates · 12d0274 | [31](https://github.com/M7mdNassar/Balagh/issues/31) · ranked links, dismissal and atomic closure |
| 7 | feature/32-analytics · 2dcece9 | [32](https://github.com/M7mdNassar/Balagh/issues/32) · scoped SQL metrics, bounded tools and CSV |
| 8 | chore/17-release-acceptance | [17](https://github.com/M7mdNassar/Balagh/issues/17) · integrated runtime fixes, staff E5 retrieval, UI checks and operating instructions |

Compare the first branch with 0721ae7 and each subsequent branch with the
preceding one. Only the final branch contains all integration fixes. Keep
release deployment separate from branch review. The original checkout and
operator-managed Markdown remain independent of this local worktree.

#### Prepared PR description

Deliver the bilingual citizen, staff and administration workflows from SRS
§§3–5, managed knowledge, duplicate review and analytics from §§8.10–8.12,
and the release verification gates from §§13–16. Preserve one Render web
service, PostgreSQL queues and the manually started Mac worker. Alembic
0009–0017 extends 0008. Earlier migration files are unchanged.

Focused local checks across the batches covered restricted roles, worker
recovery, citizen tracking, language switching, voice and photo fixtures,
draft preservation, callback navigation, staff decisions, notes, mapping,
version retirement, duplicate decisions and scoped metrics. The disposable
PostgreSQL 17 knowledge test upgraded to head, downgraded an empty database
to 0006 and upgraded again to 0017. Mock provider responses verified citation
and retry handling. Ruff, mypy, ESLint, TypeScript and Vite passed. Chrome
used synthetic localhost responses for language switching, staff login,
queue and detail navigation, administration, library, analytics, overview and
mobile tracking. Returning to the queue reused its cached result.

| Local observation | Merged 0721ae7 | Candidate |
| --- | ---: | ---: |
| First start request after TestClient startup | 31.9 ms | 26.6 ms |
| First new-report callback | 25.8 ms | 24.9 ms |
| Median time to begin mock callback acknowledgement, ten warm taps | 2.9 ms | 2.9 ms |
| Warm webhook median, twenty requests | 21.4 ms | 21.6 ms |
| Warm webhook nearest-rank p95 | 24.6 ms | 25.3 ms |

The timing sample used alternating start and new-report events with private
Unix sockets, no external transport and no load generation. No material
speedup was established. One offline E5 run loaded the pinned assets in
2768 ms and encoded one Arabic query in 21 ms. The matching invented passage
ranked first among two. Normalization and 384 dimensions were verified.
Neither sample establishes live latency or retrieval quality.

Remaining acceptance requires owner review of source publication, English
answer policy, provider data handling and limits, retention, migration roles
and deployment timing. Staff results are cited excerpts. Uploads accept
UTF-8 Markdown/text. Removal is archival. Analytics questions use a fixed
bilingual catalogue. Test cold starts, actual Telegram visibility, Groq
quality, cross-device usability and recovery with authorization before
claiming production readiness. See the [runbook](PRODUCTION_PILOT.md).
