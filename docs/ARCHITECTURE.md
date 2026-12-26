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

**Identity and workflow.** FastAPI owns staff sessions and citizen website token exchange. One backend permission rule evaluates role, municipality, department, assignment and ownership as applicable. The Telegram module verifies the webhook secret, deduplicates updates and persists conversation state. Trusted in-process services derive citizen identity and issue reports/tokens. Report assignment is separate from its eight-state lifecycle. FastAPI rechecks the staff session and report scope for each private attachment, then streams the bounded object from Storage through the same origin. The legacy URL endpoint returns only this protected application path. Browser bundles contain public API configuration only.

**Domain boundaries.** Start with SRS Table 7.1 when adding a domain. Route handlers validate input and delegate to services. Services enforce rules and use repositories for persistence. Separate identity, reports/workflow/assignments, media, Telegram/notifications, knowledge, analytics and audit as implementation reaches each. Create modules when they own working behavior.

**Processing.** The Telegram draft interaction transcribes Arabic voice with citizen confirmation or text fallback. Confirmation commits the report, initial history, attachment metadata, draft closure and citizen reference notification in one transaction. Optional image jobs are enqueued after commit and reconciled from committed image attachments if the first enqueue is interrupted. Both paths use the same database uniqueness rules. PostgreSQL holds jobs and attempt history. The worker claims short leases, fences result writes, and retries transient failures. Telegram delivery is at-least-once, with a possible duplicate if a send succeeds before its outcome is recorded.

**AI and data access.** LangGraph fans out triage, priority, and deterministic location checks on a committed report snapshot. PostgreSQL agent runs resume successful branches after retries, and publishing stores suggestions separately from official report fields. Staff decisions go through the scoped FastAPI service in an audited transaction. Replaceable ASR, vision, LLM and embedding adapters own provider I/O. Humans approve operational decisions and duplicate links. Embedding outages retain deterministic duplicate retrieval. In citizen Q&A, filter to the municipality's active approved PUBLIC sources before retrieval; cite the source or state that verified information is unavailable. Keep INTERNAL documents, report details and operational tools outside this path. Staff RAG and analytics use the caller's permissions. The citizen Q&A state is separate from the report draft.

**Storage and deployment.** Supabase PostgreSQL stores reports, jobs, and audit history. Private Storage holds media. Alembic owns schema evolution. The approved [pilot layout](PRODUCTION_PILOT.md) serves React and FastAPI from one Render Free web service. The worker runs on the operator's Mac with its own login and resumes due work from PostgreSQL when the Mac comes back online. Public
knowledge uses pgvector with pinned, locally generated 384-dimensional
embeddings. The separate citizen question queue persists attempts and leases.
A cached answer is reused for delivery retries while its sources remain active.
The web runtime can enqueue questions; the worker can read public active
knowledge; indexing uses an explicitly authorized operator connection.

## Report maps and hotspots

SRS §§3.3, 8.11.4 and 8.12.1. An owner-scoped citizen detail and the
authorized staff queue now include nullable latitude and longitude.
Staff can map the current filtered page (up to 50 records) or one report.
Tracking shows only the opened report. Text-only locations stay unpinned.
Reports at the same point share a marker. The analytics map uses the same
read-only geographic result as the table. Its label is a rounded coordinate
pair with two decimal places. It shows up to 60 cells of 0.01° with at least
three reports per cell after scope and date/category filtering. Counts
measure reporting activity. They cannot establish actual incident rates.

Leaflet loads on opening a map. The browser requests visible tiles from
OpenStreetMap, which receives the IP, site origin and tile area. Report IDs,
references, coordinates and session tokens are never added to tile requests.
Precise markers and grid overlays are drawn in the browser. Keep attribution,
browser caching and the origin-only tile referrer per the
[OSM tile policy](https://operations.osmfoundation.org/policies/tiles/).
The public tiles are best-effort for interactive pilot traffic. Keep list
and detail views usable independently of map availability.

## Integrated release candidate

The API serves React at the root, tracking routes and staff routes. Language
preference is stored in the browser for the web and on the Telegram
conversation for the bot. A ten-minute question window coexists with the
draft. Confirmation, history, creation audit and notification scheduling share
one database transaction. Q&A retries recheck public source eligibility before
delivery. Telegram transport remains at least once.

The manual Mac worker shares a verified E5 instance across citizen questions,
managed editions, staff search and optional duplicate embeddings. The
original publication registry stays authoritative for the existing corpus.
New versions are reviewed through the staff library. The indexer uses a
fenced lease and atomic version change. Staff search stores ranked references
for at most one request per account and filters the referenced passages again
on each read. Retired versions are unavailable to both audiences.

For each question, the Worker divides eligible chunks into numbered literal
passages in memory. Groq returns an answer and a selection of passage IDs.
The Worker resolves each ID against that request's sources and copies the
supporting text itself. Unknown IDs, missing evidence, untrusted links and
unsupported numbers cause abstention. Sequential numbered lists become
bullets before numeric validation. The website clears citizen query data on
session changes and blocks report reads after a failed tracking exchange.

When the municipality pauses vision, its image jobs remain queued. An
independently enabled report analysis can proceed with missing-image markers.
After vision resumes, staff can request a new analysis with the new evidence.

Revision 0018 adds an operator-approved internal scope for unofficial
municipality-wide guidance. The staff worker verifies current membership
and role, retrieves only authorized INTERNAL chunks, and optionally sends
the question and approved guidance to Groq. Department editions remain
local excerpts. Answers require literal evidence and are withheld if any
reference is no longer eligible. The authenticated API rechecks actor,
tenant, department, version and validity. Telegram uses only the PUBLIC
query path. Neither assistant can perform municipal actions.

Submission and reanalysis schedule duplicate scanning. The worker records a
bounded scan, and staff requests re-rank authorized, earlier reports against
current data. The default 90-day window, 150 m radius and 55 percent review
cutoff can be overridden with the municipal duplicate_detection keys days,
radius_m and threshold_percent. This cutoff applies only to duplicate review.
Among qualifying pairs, show nearby text matches first, other nearby or
text matches next, then meaning-only matches and finally distant matches.
Within each group, sort by the weighted score. The eight-result limit applies
after grouping. This distinguishes corroboration from raw E5 similarity.
For weak trigram matches, Arabic word overlap requires two distinct shared
words of at least three characters. Authorized staff see excerpts on demand.
Scan snapshots and decision evidence retain signals without the excerpts.
Available category, time, lexical, geographic and same-model semantic signals
are weighted independently. Both report locks are taken in UUID order before
a human decision. No linked citizen details are sent to the other reporter.

Analytics uses a dedicated read-only SQL role selected by FastAPI. Heads see
reports currently assigned to their department. Unassigned mapped reports
can still appear in the separate triage queue. Each tool uses a bounded
received-date cohort in Asia/Hebron. Geographic cells require at least three
reports. The staff browser can export the returned aggregates without a
background export service. Only the backend can authorize the tool and
record its audit entry.

## Phase 2 review candidate

**SRS §8.12.** Both report list routes use the same authorization and filter
query. The export projection covers all matching pages in one statement,
rejects more than 1,000 rows and omits IDs, coordinates and free text.
React produces quoted UTF-8 CSV. The print action reloads the scoped report
and renders its reference, official fields, department and status timestamps
in an isolated print view. Choose Save as PDF in the system dialog.
Arabic and English questions select allowlisted aggregates with validated
dates and category IDs. The read-only SQL role and audit path remain shared.
Use the date inputs for other periods. Department rankings count assigned
reports only. Growth compares the preceding equal interval.

**SRS §§8.3 and 8.10.** An administrator can import text PDFs up to 5 MiB,
40 pages and 32,000 extracted characters. Verify reading order, title,
scope, expiration and page headings before approval. Rejecting a page
rejects the file. For scans or ambiguous layouts use privately reviewed
OCR text with page headings. No original file goes to the server. Draft
creation serializes duplicate checks per municipality and scope. Approval
uses the existing durable version job and atomic activation. New editions
keep page and section chunks separate. Existing documents stay untouched.

After successful analysis branches, local E5 retrieves a bounded selection
using the report and suggested catalog labels. The worker retains document
IDs, ordinals and digests in job metadata. The staff API rechecks scope,
current department, publication and validity before returning source text.
Compare the literal passage with the advisory reason. A topical match
does not prove a recommendation. Telegram uses independently checked
public citations and optional HTTPS links. No reference grants access.

**SRS §§12.3–12.5.** Administrators can inspect seven-day job outcomes,
attempts, errors and p95 durations, recent worker contact, incomplete
analysis links and filtered audit events. Provider logs include model,
transport outcome, latency and numeric usage when returned. They exclude
request and response bodies. Dead letters can be archived or, when eligible,
requeued for three further attempts. The write checks tenant, DEAD state,
attempt number, administrator and CSRF, then audits in the same transaction.
Superseded status events and blocked recipients are ineligible for dashboard
retry. Delivery remains at least once.

## Staff review and evidence

The queue exposes pending High and Critical increases to heads and administrators
in their existing report scope. Use only the latest analysis and compare its
expected priority to the current value. The official critical queue and export
fields use recorded decisions. Category alone cannot support a hosted priority
suggestion. The location check is deterministic. Retrieval after analysis
provides references for staff comparison and cannot retroactively justify a
model output.

Both assistants omit repeated literal passages within one document, section
and attribution. Staff may see directly matching authorized guidance when
the generator abstains. These excerpts remain separate from verified answers.
Document eligibility and staff scope are checked again at display time.

## Municipal AI controls and accounting

The API transcribes confirmed-path Telegram voice inputs before the user
reviews the transcript. Editing or replacing the text keeps the draft in
`AWAITING_VOICE_CONFIRM` and rotates the button nonce. Confirming that text
opens the media step. Only the separate final confirmation submits the report.
The API also offers opt-in analytics tool selection on revision 0022. Only
the question is sent. Staff confirm metrics and use explicit filters before
PostgreSQL computes the results. Direct questions use the local parser and
may specify a period and a single category. AI suggestions select up to
three measures and never override the staff member's filters. Answer cards
show the effective scope and link to the underlying figures. Review and
resolution times each count only reports with the corresponding event.

The Mac worker performs all other hosted
inference and local E5 work. Existing domain queues and fenced results own retries.
Revision 0020 adds one execution receipt per instrumented attempt, linked by
subject UUID to a draft, job, analysis, question, search, edition or report.
A receipt describes model execution. Check the domain record for publication,
citation validation, delivery or a staff decision. No prompt, transcript,
provider body, key or contact details enter the ledger.

The restricted API owns speech and analytics receipts. The worker owns the
remaining operations. Both count hosted reservations. The FastAPI
administrator endpoint restricts aggregates to the acting municipality and
returns no subject IDs. The monthly counter uses Asia/Hebron boundaries.
A short transaction serializes hosted reservations and audited policy edits
per municipality. Provider I/O occurs after commit. A blocked call cannot
consume the cap. A crash after reservation still counts, and unfinished
receipts older than ten minutes display as interrupted. A failed final
receipt update is logged without forcing a repeated provider call.

Server flags and presence of credentials bound what the municipal controls
can allow. The existing report analysis control remains separate. Pausing
semantic matching suppresses existing vector scores and new embedding
claims while lexical and geographic matching continue. Paused image jobs
stay queued. A quota refusal releases the image lease and defers it one
hour without spending an attempt. The receipt records the refusal.
Management reports use the previous seven complete local days or previous
calendar month, preserve department/category scope and omit employee load.

## Web loading and report changes

The staff shell loads analytics, administration and the library on demand.
A page boundary keeps navigation available if a section fails to load.
Local status text describes pending work. The decorative activity bar follows
query and mutation activity and does not estimate completion time.

Each report write refreshes its own section. The shared refresh policy
invalidates related data such as permissions after a status change and the
workflow version after a human applies a suggestion. The API still checks
every decision. Analysis polling lets slow reads finish, pauses in hidden
tabs and stops after three minutes. A manual status check remains available.

Dismissal records a decision on one suggestion and leaves report fields and
citizen notifications alone. The location check describes the submitted
evidence. Staff use the information request action to ask for a corrected
pin. Acceptance requires an exact or approximate location. The responsible
department is chosen during acceptance from the current category mapping.

With report workflow enabled, an authorized department head or administrator
can set the official priority independently of AI on an in-scope report
unless closed or rejected. POST `/api/v1/staff/reports/{id}/priority` checks
the report version under lock. A change increments the version and records
the actor, previous and new levels and required internal reason in the same
transaction. An older priority suggestion with a different expected value
cannot overwrite that decision. No new analysis job is required.

## Telegram and citizen question latency

Menu responses run in FastAPI. The webhook starts callback acknowledgement
independently and commits each state change before returning the prompt or
editing a message. The update claim gates account mutation and conversation
initialization in one statement. Locking the conversation remains separate,
followed by a fresh snapshot for an existing draft. Step updates return
the saved draft for rendering. Concurrent photos retain the same step
token. Confirmation pipelines ordered writes when supported and always
waits for transaction commit before returning the reference. The API and
worker can reuse idle provider HTTP connections for up to 30 seconds.

Telegram intake and the Mac worker each own a separate async pool under
their existing restricted login. All job loops share the worker pool.
Connection checkout validates the session. Transaction-local search paths,
timeouts, commit and rollback are preserved. Staff and citizen web share the API pool. Readiness and
operator paths use separate connections. No database connection
is held for citizen embedding, Groq inference or Telegram answer delivery.

A healthy empty citizen question poll waits 500 ms. A failed poll waits
three seconds. Claims combine expired final-lease cleanup and selection in
one statement using disjoint attempt ranges. The same statement checks the
recipient and reserves a local embedding receipt only for a new generation. At delivery, a fresh transaction rechecks cited
sources and recipient eligibility after committing the answer. This keeps
delivery retry independent from generation. Provider reservations and
completion records retain their own transactions.

The notification loop runs lease recovery and draft expiry alongside
image reconciliation on a ten-second cadence, independently of the
number of deliveries. Expired drafts are still rejected on access.

## Pilot readiness changes on 0021

The confirmation transaction transfers draft attachments via DELETE RETURNING
and records initial history before clearing the draft. The reference is returned
after commit. A separately durable notice remains available for delivery
recovery. Voice and photo processing still finish in the API outside database
locks. After 700 ms a cancellable Telegram typing indicator runs once. It has
no delivery or persistence responsibility.

The triage response can supply an Arabic summary up to 320 characters in its
existing agent result. Aggregation persists it in the version's summary field
alongside any missing-image warning. Older results may have no summary.
The summary grants no decision authority. React renders generated text as a
limited set of text elements and derives navigation from authorized evidence.
Telegram applies explicit UTF-16 entities to cited answers at delivery.

The local E5 query receipt commits alongside the corresponding citizen or
employee claim. Cached delivery retries skip generation. The Worker checks
the live staff request token, lease, actor, role, active department and
approved edition hashes in the hosted reservation transaction. No connection
is held during the provider call. The API rechecks source eligibility on read.
The Worker includes seven-day counts in a reserved `questions_7d` member of
its existing heartbeat JSON. The admin API separates counts from capability
flags. No additional role can read citizen question rows.

A valid-origin tracking exchange revokes the prior browser session even if
the new token fails. The reports and library list endpoints accept bounded
`limit` and nonnegative `offset`, retaining array responses. Citizen detail
accepts `history_offset` from the newest visible entry and returns up to 50
events chronologically with `older_history` indicating another page.

An already assigned report awaiting citizen information may be reassigned
by a scoped head or administrator without changing the paused status or
deadline. A pending reopen request must be decided explicitly. When the old
assignee is ineligible the workflow returns eligible `replacements`. An
approved reopening can include `replacement_id`. The existing report lock,
version, assignment history, audit and notice transaction cover this change.

## Telegram Mini App

[Issue #55](https://github.com/M7mdNassar/Balagh/issues/55) adds an opt-in
Vite entry at `/mini` served from the API origin. The Telegram bridge is
isolated to this entry. The staff site and the single-use `/track` entry
continue to use their own authentication. See the
[owner checklist and screenshots](TELEGRAM_MINI_APP.md).

FastAPI verifies the Telegram launch, requires an existing private-chat
account and opens an isolated session. Only hashes of the launch signature
and session token are stored. The browser holds its bearer in memory.
The session response includes active services, language, a resumable draft,
personal counts and recent reports. The API checks ownership again on
each read or action, including photo downloads. Static assets with content
hashes are cacheable. Private responses and the shell have no-store headers.

The Mini App and chat adapters share the Intake application service,
conversation lock, expiry, media reservation, report confirmation, follow-up
and notification paths. Draft text saves use a revision-bound buffer.
Submitting again with the same confirmation nonce returns the citizen's
existing reference. Private media and speech I/O happen outside the database
transaction, then the API checks the current draft before accepting the result.
Browser voice input is normalized to 16 kHz mono PCM WAV. Chat uses Ogg Opus.
The location rules from the separate evidence-review candidate are shared
without importing its unrelated staff or hosted analysis changes.

Revision 0023 adds Mini App session hashes and draft edit fields. A unique
Mini App question key provides a separate idempotency namespace from chat
update IDs. The existing worker still delivers answers to Telegram. It
retains a temporary Mini App copy for successful answers and reuses the
same cited public sources. FastAPI checks current source eligibility again.
Read access ends after ten minutes. Worker maintenance clears expired text
on its next pass. The app polls only while waiting for an answer, with a
bounded number of polls and a manual refresh option.
