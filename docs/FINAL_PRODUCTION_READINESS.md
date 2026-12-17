# Balagh pilot acceptance

17 December 2026 · [#17](https://github.com/M7mdNassar/Balagh/issues/17) and #18, #25–32 on [Project 2](https://github.com/users/M7mdNassar/projects/2). Keep In Progress until signed acceptance. Baseline is PR #42, main 464f378. This document distinguishes implementation from acceptance.

## Evidence before changes

**Partial.** Web and API on Render returned the merged SHA and HTTP 200 on health and readiness. Services advertised tracking and questions. One initial health read took 38.57 s. Record warm intake separately. A TLS-verified read-only inspection confirmed revision 0021, private media, 7 eligible public documents with 27 vectors and 9 staff guidance documents with 118 vectors. The transaction rolled back. Telegram webhook URL and types matched with zero updates pending. This does not demonstrate delivery. The manual Mac Worker was stopped with a stale heartbeat.

| Capability | Configuration and evidence | Live status |
| --- | --- | --- |
| E5 | Mac-only intfloat/multilingual-e5-small, 384 dimensions, pinned versions match. Reused for retrieval, duplicate and policy jobs. | Configured, stopped |
| Citizen | Groq openai/gpt-oss-120b, public only. Seven days had 12 abstentions and one cited answer, all before local pull. Synthetic local citation regression passed on merged code. | New delivery unverified |
| Employee | Same model for approved unofficial guidance only. Department sources stay local. One successful receipt after pull, temporary result expired. | Citations and label unverified |
| Analysis | Municipal switch on, Mac configuration present. Groq openai/gpt-oss-20b. Five orchestration successes. Historical failed priority attempt and interrupted policy receipt require distinguishing attempt from final result. | Stopped, advisory only |
| Photos | Groq qwen/qwen3.8-27b. Seven successes and one historical failure. | Stopped, current report unverified |
| Speech | Render calls Groq whisper-large-v3-turbo. Four successes in seven days. | Historical success, current flow unverified |

No municipal AI pause or local cap was observed. No inference, reindex, deployment, migration or setting change was part of inspection. Provider receipts measure calls, not quality or delivery.

## Requirements and execution order

Complete means observed at the specified layer. Partial includes outstanding acceptance. Broken marks an identified defect. Missing denotes absent evidence or functionality. Needs improvement marks usable behavior with a documented cost.

| SRS v3.5 | Baseline and impact | Required change and acceptance |
| --- | --- | --- |
| FR-1–17 · #26, #25, #18 | Partial. Private intake, editing, single submission, restart, draft isolation and callbacks exercised locally. Voice and delivery need matching live evidence. | Confirm edited synthetic voice, photos, location, reference and supplementary reply. Preserve duplicate-update and stale-button checks. |
| FR-18–24, 26–31 · #28, #31 | Broken. An account change can orphan paused work. A closed report can resume with an ineligible employee. | Guard scope changes, allow authorized paused reassignment, validate reopen assignments and log replacements. Preserve deadlines, evidence rules and human verification. |
| FR-25 | Deliberate owner exception. | Keep automatic closure off, including after restart. Retain explicit exception in acceptance. |
| FR-32–36 · #17, #29 | Partial. Durable transactional notices, leases, retries and recovery tested locally. All 21 observed notification jobs were SENT. | Check synthetic recipient and safe message. Preserve at-least-once semantics, dead-letter audit and replay limits. |
| FR-37–39 · #27 | Broken. Old cookie may survive rejected exchange. Lists and history truncate. UI and API disagree after a declined request. | Clear stale identity, page all owned data and enforce one request per resolution cycle. Test reload, cross-tab, foreign ID and concurrent operations. |
| FR-40–44 · #28, #31 | Partial. Scoped workspaces, decisions, evidence and duplicate review exist. Failed media retries reload successful objects. | Verify escalation, due flags, decision scope, safe attachment retries, assignment and decision history. |
| FR-45–50 · #29 | Broken. Staff saves can race department deactivation. | Serialize validation and updates, reject invalid links. Verify account revocation, targets, permissions, CSRF and audited controls. |
| FR-51–54 · #32 | Needs improvement. Reopening clears the stored resolution date. Current metrics can be mistaken for historical events. | Label recorded resolution scope. Compare charts, links, maps and downloads under matching role, date and category filters. Keep predefined read-only tools and refusal audit. |
| FR-55–58 · #30, #25 | Partial. Durable editions and retrieval work locally. Assistant may poll while offline, and catalog silently caps editions. | Bound polling, explain delay and expiry, page editions and revalidate hosted scope. Require cited live answers, retirement denial and source isolation. |
| FR-59–64 · #18, #31 | Partial. Fenced LangGraph branches, versioned recommendations and accounting implemented. | Preserve partial retries, evidence, model identities and staff ownership. Verify new synthetic report from confirmation through reviewed suggestions. |

## Page and operational checks

1. **Required, integrity first.** Sign-in, overview, queue, detail, workflow, accounts, departments, categories and tracking must maintain authorization across role changes. No internal notes in tracking or private media links in public responses. Reject stale versions, wrong department and wrong owner. Verify evidence and assignment while paused and after reopening.
2. **Required, knowledge.** Staff assistant and library must distinguish delay, expiry, abstention, source-only results and failure. AI controls and operations must separate heartbeat, attempts and delivery. Revoke access before provider dispatch and display. Keep health-independent Telegram menus and durable retries.
3. **Important, usability.** Public landing must recover from service lookup errors. Tracking list and timeline, report gallery, library, analytics, maps and exports need actionable navigation, fallback states, keyboard focus and clear scope. Check Arabic RTL and English LTR at 390, 820 and 1366 px. Preserve privacy explanations, accessible tables, reduced motion and map attribution.
4. **Important, performance.** Six historical Worker attempts had median 15.16 s duration, 2.90 s eligibility wait, 14 ms embedding, 2.29 s retrieval, 1.39 s generation, 272 ms delivery and nine DB transactions. Timers overlap. Reduce round trips before changing inference. Preserve cap serialization, committed receipts, lease fencing and authorization before send. Compare matching attempts after owner cutover.
5. **Optional, deferred.** No hosting move, new queue, vector index, new model or re-embedding justified by this sample.

## Release gates

- [ ] FR matrix and SRS §15 scenarios have dated evidence, including all restricted cases N-01–12 and documented exceptions. Preserve critical decisions and review sign-off.
- [ ] NFR-1–6 and 13. Record measured intake, dashboard, queue, analysis, retrieval and analytics targets separately from capacity assumptions. Single samples cannot demonstrate percentiles or pilot capacity.
- [ ] NFR-7–12. Verify restart, replay, partial failure, notification recovery, role isolation and private storage. Record Free web idle delays and manual Worker availability.
- [ ] NFR-14–17. Review workflow coverage evidence, sanitized diagnostics, accessible bilingual flows and actual provider usage against approved limits.
- [ ] NFR-18. Record owner-provided recovery evidence or explicit exception. No live restore or data changes during testing.
- [ ] Owner publishes and deploys approved release. Confirm exact SHA and compatibility before manual start, then observe a fresh heartbeat. Complete the [connected walkthrough](PRODUCTION_PILOT.md#connected-acceptance-on-0021) with one synthetic report and two questions. Verify citations, analysis, tracking, notification, feedback and reopening. Keep failed or unavailable results open.

## Local implementation and verification

The first commit records the baseline above. The following changes are local.
Production remains at the observed baseline until a matching owner cutover.

| Batch | Result and evidence |
| --- | --- |
| 86fdc38, 9c27a3e · #28, #29 | Fixed paused account conflicts, reassignment, department synchronization and replacement eligibility. Direct transitions previously could mark pending citizen requests declined, so the API now requires an explicit decision first. The restricted-role workflow case passed with stale-form rejection, employee replacement, edited voice, supplementary replies, evidence and human verification. |
| ae749eb · #27 | Session rotation, rejected exchange, landing recovery, paging and one request per cycle. Restricted API tests covered replay, other-owner denial, feedback, decline, logout and 101 visible timeline events across three pages. |
| fe667c4 · #18, #25, #30 | Local query accounting now shares the claim transaction. Citizen generation used eight transactions, previously nine. Cached retry used three and skipped inference. Arabic topic checks strip diacritics and use selected passages. Role revocation during retrieval prevented a hosted reservation. A simulated provider denial left authorized extracts available. Edition isolation and retirement passed. |
| fe667c4 · #17, #28, #29, #32 | Seven-day outcome counts passed under restricted credentials, including abstention and failed delivery. Concurrent quota enforcement and separate catalog permission checks passed. The trend counts the latest recorded resolution until reopened. Earlier submissions, reopening and queue totals were checked against a synthetic cohort. |

Ten distinct focused backend cases passed. The following are the test names
without the common test prefix. Repeated cases were limited to changed paths.

- report_workflow_uses_runtime_roles_and_durable_notifications
- citizen_tracking_with_restricted_api
- public_knowledge_scope_and_recovery
- citations_use_full_quote_to_distinguish_sections
- cached_answer_rechecks_sources_and_reclaims_final_lease
- employee_guidance, editions, municipal_controls_and_shared_budget, catalog_and_scope, metrics

Targeted Ruff, mypy, ESLint and frontend type checks passed. Isolated Chrome
used synthetic HTTP responses. At 390, 820 and 1366 pixels, Arabic and English
checks found no viewport overflow on landing, tracking history, library,
gallery, analytics and administration. Checked same-tab and cross-tab session
changes, expired links, refresh, paging, two citations, service lookup retry,
and delayed and expired searches. Retrying the failed photo made one extra
request for that photo and none for the successful photo. Mobile reopening
required a deliberate decision and a replacement for approval when needed.

Earlier evidence for unchanged paths remains in [progress](PROGRESS.md).
Live RAG delivery, production response-time percentiles, final role walkthrough,
recovery evidence and sign-off remain open. A failed or unavailable scenario
cannot be signed off from a fixture result.

## Review summary

Refs #17, #18, #25–32. Review the scope above against SRS §§4–6 and 12–15.
The candidate retains revision 0021, existing restricted logins, model
assignments and the manual Mac Worker. Use the
[owner walkthrough](PRODUCTION_PILOT.md#connected-acceptance-on-0021)
after merge. Keep the issues open for connected acceptance.
