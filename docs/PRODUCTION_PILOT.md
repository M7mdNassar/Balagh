# Production pilot runbook

This release covers one municipality, Telegram report intake and reference delivery,
and authorized staff review at `/staff`. Approval to prepare the code is separate
from approval for remote inspection, GitHub publication, database changes, Render
deployment, webhook cutover, or hosted AI. Use synthetic reports for the first
live rehearsal.

## Demonstrating AI with synthetic examples

Use an approved demonstration environment. Live submissions create real records
and hosted calls can consume quota. Verify the Worker heartbeat and enabled
capabilities in municipality administration. Use synthetic details and photos
without people or identifiers. Keep demonstration answers alongside the evidence.

1. Ask Telegram `/ask كيف أبلغ عن تسرب مياه؟`. Check the public document
   and section. Ask about an unsupported individual case and check abstention.
2. Report a simulated leak by voice, correct one detail before confirmation,
   attach a matching image, add a test location and confirm submission separately.
   Track the reference. Compare the photo, caption and corrected description.
3. As a head or administrator, open the report and jump to analysis. Compare
   proposed and official values, uncertainty, evidence and missing inputs.
   A priority flag is conditional. Check the official queue before and after
   a human decision. Keep decisions within the approved demonstration scope.
4. For a second synthetic description of the same incident, begin review and
   compare location and text against semantic similarity. A different incident
   with similar wording is a useful counterexample. Confirmation closes the
   secondary report. Stop before confirmation unless authorized.
5. Ask the Employee Assistant what to document during a site inspection.
   Check the returned excerpt and its guidance label. Never use internal
   passages for the citizen demonstration.
6. In analytics choose the test dates and category. Check the counts against
   the known examples. If suggestions are enabled, ask whether volume rose
   and review time improved. Confirm the proposed metrics and filters.
   Show completed and failed steps, decisions and measured response times.
   Distinguish model execution, human acceptance and verified correctness.
   To measure time savings, time equivalent reviews with and without assistance
   and compare them against the same human-reviewed reference decisions.

## Optional analytics suggestions · 0022

Deploy matching API and Worker code with GROQ_ANALYTICS_ENABLED off before
using the new municipal pause control. Both versions must understand the
analytics control. The new API accepts 0021 while suggestions are off.
After approval, verify the sole head is 0021 and from backend run
`uv run --no-sync alembic -c ../supabase/alembic.ini -x deployer=YOUR_OPERATOR_ID upgrade 0022`.
Verify 0022, its audit entry and readiness. Rollback refuses to discard
analytics receipts or active pause settings.

Only after hosted processing approval, set GROQ_ANALYTICS_ENABLED=true on
the API with GROQ_API_KEY and check readiness. Try a synthetic compound
question and confirm the proposed metrics and form filters. Only the explicit
suggestion action sends question text to Groq (openai/gpt-oss-20b).
Questions are audited. The API uses the shared municipal budget and a
ten-second deadline. Staff can still run presets when suggestions are paused.

## Connected acceptance on 0021

On 17 December 2026 the pilot was at revision 0021 and Render served
464f378 (PR #42). The [readiness changes](FINAL_PRODUCTION_READINESS.md)
are a separate local release. No new migration, webhook, key, setting or
index operation is required. Keep automatic closure off.

1. The owner checks `balagh-worker status` and keeps it stopped during
   cutover. The launcher uses the current checkout. Do not start it on a
   review branch. Publish the branch and review the PR against main.
2. After approval and merge, run from the repository root on the Mac.

   ```sh
   git switch main
   git pull --ff-only origin main
   git rev-parse HEAD
   (cd backend && uv sync --locked --group migrations --group embeddings)
   ```

3. In balagh-web choose Manual Deploy and the same merged commit. Verify
   both responses return 200 and X-Balagh-Release equals the full local SHA.

   ```sh
   curl -fsS -D - https://balagh-web.onrender.com/api/v1/health
   curl -fsS -w '\n%{http_code}\n' https://balagh-web.onrender.com/api/v1/ready
   ```

4. Only after both checks pass, the owner runs `balagh-worker start` and
   `balagh-worker status`. Refresh Staff → Administration → AI controls.
   Require a new heartbeat within three minutes and the expected capabilities.
   On a mismatch leave the Worker stopped or run `balagh-worker stop`.
   Resolve the version or configuration mismatch without deleting jobs.
5. Use only the two synthetic questions and one synthetic report below.
   The owner drives the signed-in sessions. Keep verification read-only.
   Record the outcome and scope of the cited sources without copying private
   text. A heartbeat snapshot predating the new Worker may lack outcome counts.

- Telegram — `/ask كيف أبلغ عن تسرب مياه؟`
- Employee Assistant — `ما الذي يجب توثيقه عند المعاينة الميدانية؟`

The staff answer must label unofficial guidance. A successful provider receipt
alone cannot confirm that evidence was accepted or a reply was delivered.
Follow the answer's source links to the authorized passages. Verify the
public answer cites public material only. Use the AI controls' seven-day
outcomes to distinguish abstention from generation and delivery failures.

Submit one clearly marked synthetic report via the bot. Edit and confirm
a short Arabic voice message, attach a synthetic image, select a safe test
location and submit once. Check the reference, private tracking link, image
caption and advisory analysis. Compare the summary and suggested priority
with the submitted description and linked photo. Verify the human decision
controls and check that generating suggestions did not apply them. Use existing authorized staff accounts for
review, acceptance, assignment, an information request and reply, evidence,
resolution and human verification. Verify public summary, feedback, reopening
decision, report history, scoped analytics and the resulting notifications.
Use disposable fixtures for outage and unauthorized-action tests.

## Historical initial cutover to 0021

The starting revision for the original 0021 cutover was 0020. No new secrets, service,
model, webhook or knowledge import is required. Leave automatic closure off.
Do not run the candidate worker on 0020. The on-demand launcher uses this
checkout, even when the checked-out branch has not been published.

1. Review and merge the candidate after owner authorization. Coordinate a
   short cutover with the worker stopped. Confirm the approved merge SHA on
   the Mac. In `backend/`, run `uv sync --locked --group migrations --group embeddings`.
2. With explicit migration approval use the existing private operator DSN,
   verified TLS and the established Alembic operator environment. Confirm a
   single 0020 with `uv run --no-sync alembic -c ../supabase/alembic.ini current`.
   Stop on unexpected state. Replace YOUR_OPERATOR_ID with the acting
   deployer. This revision updates the two notification type/report checks and
   records the migration audit. It does not process existing questions.

   ```sh
   uv run --no-sync alembic -c ../supabase/alembic.ini -x deployer=YOUR_OPERATOR_ID upgrade 0021
   uv run --no-sync alembic -c ../supabase/alembic.ini current
   ```

3. Confirm the single 0021 head and MIGRATION_APPLIED audit entry. Old and
   new images require their matching revision for readiness. The owner deploys
   the approved merge to balagh-web with unchanged settings. Verify the release
   header on /api/v1/health and HTTP 200 on /api/v1/ready before the owner
   runs `balagh-worker start` and `balagh-worker status`. Confirm a new
   heartbeat and active capabilities in staff administration. On mismatch,
   keep the worker stopped and coordinate a forward fix. Retained question
   notices prevent downgrade. Never discard jobs for rollback.
4. Use synthetic data only for approved live acceptance. Follow the Telegram
   responsiveness section below. Confirm a cited public answer, employee-only
   guidance and denial from citizen scope. Check the existing job receipts
   for speech, vision, analysis, retrieval and delivery. Never send real
   citizen records for testing. Confirm that a pending outage returns a
   queue acknowledgement and terminal failures create a recoverable notice.
5. Walk one report through voice confirmation or text fallback, photos,
   location, reference, assignment, an information request, supplementary
   evidence, verified resolution and tracking. Check private media access,
   human decisions, notification delivery and scoped analytics. Compare warm
   menu and queue timing with the documented targets. Record measured
   outcomes separately from configuration and deployment.

## Historical cutover to 0020

**Previous release.** The older sections below are
historical. Do not replay them. No webhook change, new credentials, new
service or reimport is required by this revision. Do not sync the reference
`render.yaml` to an existing blueprint. Keep the existing Render Free web
service and its health probe. Only the owner deploys and controls the Mac worker.

1. After the reviewed branch is merged and the owner approves the window,
   record the merged SHA and compare with the intended Render commit.
   Check pending questions, media, analyses and notifications before allowing
   provider calls. A cutoff on reports does not exclude queued photos or Q&A.
   Use the pilot checkout, never a temporary development worktree.

   ```sh
   cd "/Users/mac/Cellula Projects/Balagh"
   git status --short
   git switch main
   git pull --ff-only
   git rev-parse HEAD
   balagh-worker stop
   balagh-worker status
   cd backend
   uv sync --locked --group migrations --group embeddings
   uv run --no-sync alembic -c ../supabase/alembic.ini current
   ```

2. Use the existing private operator `DATABASE_URL` with verified TLS,
   the correct project and psycopg driver. Require separate authorization
   for production DB access and upgrade. From a single 0018 or 0019 head,
   Alembic applies only outstanding revisions. At 0020 skip the upgrade.
   Stop on another revision or a failed statement. Replace YOUR_OPERATOR_ID
   with the acting operator identifier.

   ```sh
   uv run --no-sync alembic -c ../supabase/alembic.ini -x deployer=YOUR_OPERATOR_ID upgrade 0020
   uv run --no-sync alembic -c ../supabase/alembic.ini current
   ```

   Confirm a single 0020 and the corresponding MIGRATION_APPLIED upgrade
   entries for 0019 and 0020. The old readiness endpoint can fail during
   this window. Do not replay migrations, drop receipts or reset history.

3. Compare both runtimes with the table below. Keep approved values and
   permissions. Enable hosted paths only after explicit approval. If a cap
   must apply before any inference, keep hosted flags off until an
   administrator saves the cap in the updated UI. Set the existing analysis
   control independently. This release introduces **no new environment keys**.

   | Runtime | Required configuration for full acceptance |
   | --- | --- |
   | Render | Keep restricted `PROCESSING_DATABASE_URL`, CA file, Telegram token and webhook secret, private Storage credentials, municipality, session secret and allowed origin. `APP_BASE_URL=https://balagh-web.onrender.com`. `DURABLE_PROCESSING_ENABLED=true`, `STAFF_REVIEW_ENABLED=true`, `REPORT_WORKFLOW_ENABLED=true`, `USE_FIXTURE_ADAPTERS=false`, `REPORT_AUTO_CLOSE_ENABLED=false`. For speech use `GROQ_ASR_ENABLED=true` and server-only `GROQ_API_KEY`. |
   | Both | `CITIZEN_LIFECYCLE_ENABLED=true`, `CITIZEN_RAG_ENABLED=true`, `REPORT_ANALYSIS_ENABLED=true` and identical approved UTC `REPORT_ANALYSIS_FROM`. Keep the original cutoff. |
   | Mac | In `~/.local/share/balagh/production-runtime.env` keep `BALAGH_WORKER_DATABASE_URL`, private storage access and local `GROQ_API_KEY`. Use `GROQ_VISION_ENABLED=true`, `EMPLOYEE_RAG_ENABLED=true` and `BALAGH_EMBEDDING_MODEL_DIR` pointing to the cached E5 assets. Check the private prompt at `~/.local/share/balagh/knowledge/jenin/00_system_prompt.md`. Keep the manual launcher argument `--enable-workflow` and omit `--enable-auto-close`. |

4. Owner deploys the exact merged SHA in **balagh-web → Manual Deploy**.
   Check the release header against that SHA and require HTTP 200 and the
   intended tracking and question capabilities. Preserve all pending updates.

   ```sh
   curl -fsS -D - https://balagh-web.onrender.com/api/v1/health -o /dev/null | grep -i '^x-balagh-release:'
   curl -fsS https://balagh-web.onrender.com/api/v1/ready
   curl -fsS https://balagh-web.onrender.com/api/v1/services
   ```

5. In staff administration check municipal analysis permission and the AI
   controls. Set the approved monthly Groq request count. Blank leaves this
   local cap unset. Zero blocks hosted calls. Check feature permissions and
   reconcile provider-side quotas separately. After configuration and
   activation approval the owner runs `balagh-worker start` then
   `balagh-worker status`. Require a fresh heartbeat, workflow on and automatic
   closure off. Missing capabilities or a stale sample are unresolved.

### Evidence required for acceptance

Record the date, web and worker SHA, head, role, redacted scenario result,
observed model and any failure/recovery for each row. Never paste citizen
data or keys. Use synthetic inputs only after live verification approval.
The expected historical inventories are seven public documents / 27 chunks
and nine unofficial staff guides / 118 chunks. Confirm current approval,
validity and visibility before accepting differences. Do not rebuild them.

| Capability | Evidence required beyond configuration |
| --- | --- |
| Speech and image | Correct and confirm a `whisper-large-v3-turbo` transcript. Attach a synthetic photo. Check a staff-only `qwen/qwen3.8-27b` description and both model outcomes. |
| Analysis | On an eligible submitted report check `openai/gpt-oss-20b` triage and priority, deterministic location, policy evidence, independent agent statuses and a human decision. A reanalysis version must preserve the decision. |
| Embeddings | Verify Mac-only `intfloat/multilingual-e5-small` query, indexing and duplicate operations. Check lexical fallback and a staff-confirmed relationship with synthetic reports. |
| Citizen Q&A | Ask an answerable Arabic public question during a draft, an unsupported question and one limited to internal guidance. Require public citations or abstention, continued draft and no internal disclosure. |
| Staff Q&A | Check `openai/gpt-oss-120b` receipts separately for citizen and staff answers. Staff guidance is unofficial. Confirm citations and permission filtering. Ordinary restricted departmental excerpts remain local. |
| Operations | Compare monthly attempts, blocks, measured token counts and provider usage. Test a failed edition retry with an approved synthetic edition. Confirm stale requests are rejected and non-administrators cannot edit controls. |
| End-to-end | Use the [synthetic walkthrough](#live-acceptance-with-synthetic-reports) and [SRS coverage table](IMPLEMENTATION_ROADMAP.md). Include both languages, RTL/LTR, keyboard focus, narrow layouts, map fallback, CSV and printable reports. Verify denial of cross-scope actions, protected media, single-use tracking, logout and audit history. |

For NFR-1–18 attach available timing and capacity evidence against §13,
including cold starts, recovery after interruption, duplicate delivery,
bounded retries, approved usage ceiling, data retention and an isolated
restore record (24-hour RPO, one-business-day RTO). Missing evidence stays
open. Do not run load or recovery drills on Production.

If a model fails, pause that hosted path or set its municipal allowance to
zero, check the sanitized error and domain job, and restore only after
authorization. Existing in-flight calls may finish. Recheck blocked images
after the hourly deferral. Retry a failed edition from the library and
request a new analysis version only when needed. Review notification
eligibility before retry because Telegram delivery can repeat. Keep
report intake available. For a release fault, owner stops the worker,
retains the database and coordinates a compatible forward fix. Older images
can reject 0020 and downgrade refuses retained accounting data.

## Phase 2 cutover to 0019

**Historical, superseded by the controlled cutover above.**


Owner action after review and merge. No new environment variables, provider
keys, document imports or Telegram changes. Keep existing workflow flags,
E5 directory and restricted runtime logins. Keep automatic closure off.
Coordinate a short cutover. Older /ready rejects 0019 and this release
requires it for the full pilot. Keep /api/v1/health as the Render probe.

1. Stop the worker manually. In the clean Mac checkout run the following.
   Confirm the SHA is the reviewed merge. Use the existing private operator
   DATABASE_URL for the intended project with verified TLS and the
   postgresql+psycopg driver. Never use a runtime login for Alembic.

   ```sh
   balagh-worker stop
   git switch main
   git pull --ff-only
   git rev-parse HEAD
   cd backend
   uv sync --locked --group migrations --group embeddings
   uv run --no-sync alembic -c ../supabase/alembic.ini current
   ```

2. Proceed only from 0018. Replace YOUR_OPERATOR_ID with the acting deployer.

   ```sh
   uv run --no-sync alembic -c ../supabase/alembic.ini -x deployer=YOUR_OPERATOR_ID upgrade 0019
   uv run --no-sync alembic -c ../supabase/alembic.ini current
   ```

   Confirm a single 0019 head and its MIGRATION_APPLIED upgrade record.
   Stop on unexpected results. Downgrade refuses archived history.
3. On Render open balagh-web → Manual Deploy and select the same merged
   commit. Verify the release header on /api/v1/health and HTTP 200 on
   /api/v1/ready. On the Mac confirm the LaunchAgent has no
   --enable-auto-close argument. Run `balagh-worker start` and
   `balagh-worker status`. Confirm a fresh sample in staff administration.
4. Check staff filters, PDF preview, bilingual aggregate questions and the
   authorized knowledge viewer. Use only approved synthetic scenarios for
   live acceptance. Retrying a notification can deliver it twice. Check the
   event and operator context first. Never exercise recovery on live citizen
   records for testing.

## Phase 1 acceptance on 0018

Use this section only for the earlier Phase 1 release. Earlier rollout instructions describe
previous releases. Skip migrations and knowledge imports.

1. Once the PR merges, deploy the merged commit on Render. Keep the health
   probe on `/api/v1/health` and compare its `X-Balagh-Release` with the SHA.
   Verify `/api/v1/ready`. The five-second readiness budget includes connection
   and version lookup. The `readiness_database` log separates connection and
   query times. A successful query can still return an incompatible revision.
2. Set `REPORT_WORKFLOW_ENABLED=true` on Render. Retain the 0018 settings
   below, including matching analysis cutoffs. Check that the API startup
   log shows workflow and ASR enabled and that tracking and questions are
   available at `/api/v1/services`. Keep E5 and hosted answer generation on
   the Mac. Leave Telegram registration unchanged.
3. On the pilot Mac, run these commands together. Earlier worker releases
   **also closed overdue reports** when workflow was enabled. The guard checks
   for the new launcher before making any change to the private agent.

```sh
(
  set -e
  cd "/Users/mac/Cellula Projects/Balagh"
  git switch main
  git pull --ff-only
  grep -q -- '--enable-auto-close' ops/local-worker/start.py || exit 1
  agent="$HOME/.local/share/balagh/org.balagh.worker.plist"
  args=$(/usr/libexec/PlistBuddy -c 'Print :ProgramArguments' "$agent")
  case "$args" in *--enable-auto-close*) echo "Review closure settings first"; exit 1;; esac
  balagh-worker stop
  (cd backend && uv sync --locked --group migrations --group embeddings)
  case "$args" in
    *--enable-workflow*) ;;
    *) /usr/libexec/PlistBuddy -c 'Add :ProgramArguments: string --enable-workflow' "$agent" ;;
  esac
  plutil -lint "$agent"
  balagh-worker start
  balagh-worker status
)
```

Confirm a fresh worker sample in staff administration. The worker startup
log should show `workflow=true` and `auto_close=false`. Stop manually with
`balagh-worker stop`. Before reverting to older code, stop the worker and
remove the workflow argument to prevent unexpected closures.

Automatic closure requires both workflow and a **separate owner decision**.
Keep `--enable-auto-close` absent. Enabling it can immediately close existing
overdue NEEDS_INFORMATION reports as NO_RESPONSE in batches of 20, with audit
and citizen notifications. Review the affected count again before approval.
Pausing closure does not extend the reply deadline.

### Live acceptance with synthetic reports

Use an administrator, a head and two employees in one mapped department for
reassignment. Use separate browser sessions. Leave real reports untouched.

- Confirm a corrected voice draft, add a photo and location, receive one
  reference and open personal tracking. Confirm AI suggestions are advisory.
- Have the head review, accept and reassign. The assignee asks for information.
  Use the bot's `/info` instruction. Verify the same employee and work state
  return, with the resolution target shifted by the waiting time.
- Resolve with evidence, request reopening, approve it and resolve again.
  Verify as head with a public summary. Check notifications and feedback.
- Check duplicate review with a second synthetic report. Ask a supported
  public question with Telegram `/ask`, then an internal-only one. Confirm
  abstention. Check authorized citations at `/staff/library`. Avoid personal
  data in assistant questions. Record results on #17 without private payloads.

## Staff assistant release (0018)

Production has already advanced from 0017 to 0018. Do not repeat the upgrade
or citizen import. The previous web image rejects 0018 at `/api/v1/ready`.
Keep the existing `/api/v1/health` probe and deploy the matching API before
starting the manual Mac worker. Check the release header and readiness.

- On Render retain the existing Groq key for speech. Set `GROQ_ASR_ENABLED`,
  `CITIZEN_LIFECYCLE_ENABLED`, `CITIZEN_RAG_ENABLED` and `REPORT_ANALYSIS_ENABLED`
  to `true`. Use the exact Mac `REPORT_ANALYSIS_FROM` UTC value. Keep durable
  processing and staff review on and fixtures off. Follow Phase 1 above for workflow.
- On the Mac use the same lifecycle, citizen Q&A and analysis settings plus
  `EMPLOYEE_RAG_ENABLED=true`, `GROQ_VISION_ENABLED=true`, the existing key,
  E5 directory and private citizen prompt. The audited Jenin analysis switch
  is enabled. The cutoff excludes older reports from analysis. Check pending
  media and questions separately before starting. Sync the locked groups
  with `cd backend && uv sync --locked --group migrations --group embeddings`.
  Run `balagh-worker start`, `balagh-worker status` and `balagh-worker stop`
  as needed. No new web service, embedding runtime on Render or webhook change.
- Test with synthetic inputs. Open `/staff/library` as staff, verify the
  unofficial label and citations, then check Telegram `/ask` returns only
  public material. Review a voice transcript and try both correction and
  acceptance. Verify staff retain control over report decisions.
- For a **future approved change** only, run
  `backend/.venv/bin/python -m balagh.knowledge.employee_import` at the
  repository root to fingerprint the private 01–09 allowlist. After review,
  repeat with `--approved-sha256 REVIEWED_DIGEST --project-ref PROJECT_REF`.
  Changed content requires renewed authorization including hosted use.
  The importer skips unchanged versions and atomically publishes new ones
  after local embedding. Withdraw through the library. Never force a schema
  downgrade over published material. To suspend hosted staff answers, set
  `EMPLOYEE_RAG_ENABLED=false` on the Mac and restart the worker manually.

## Historical release candidate after 0008

Use this section for the stacked release ending at `0017`. Earlier release
instructions below describe individual pilot versions. Skip their migration,
initialization, ingestion and webhook commands on an initialized pilot.

1. Obtain release and target approval. Check the merged SHA, the live ledger,
   historical migration audit, PostgreSQL 17, vector and pg_trgm availability
   in public or extensions, and the operator's ability to create and grant
   a NOLOGIN role. Stop on any unexpected revision, partial state or conflicting
   role. Verify the approved recovery procedure and the maintenance window.
2. Prepare the web build and the Mac checkout at the **same reviewed SHA**.
   Keep the webhook URL, pending updates, role-specific logins and bucket.
   The existing web image may reject newer heads. Stop the Mac worker,
   coordinate the web cutover and preserve inbound retries. The candidate's
   readiness requires 0017 when intake, workflow, tracking or Q&A is enabled.
3. For an approved upgrade from 0008, use the verified operator environment
   from the repository root. Never use either runtime login for migration.

   ```sh
   cd backend
   uv sync --locked --group migrations --group embeddings
   uv run --no-sync alembic -c ../supabase/alembic.ini current
   uv run --no-sync alembic -c ../supabase/alembic.ini -x deployer=YOUR_OPERATOR_ID upgrade 0017
   uv run --no-sync alembic -c ../supabase/alembic.ini current
   ```

   Verify a single 0017 row and upgrade audit entries 0009 through 0017,
   role grants, RLS and unchanged legacy source hashes. Do not rebuild the
   existing seven-document index. Use forward repair for populated revisions.
   On failure, stop, preserve the ledger and keep all pending jobs intact.
4. Deploy the reviewed image manually to the existing web service. Check
   `/api/v1/health` and its `X-Balagh-Release` header against the full
   Render commit, then `/api/v1/ready`. Confirm cookie login, scoped queue,
   detail and sign-out over HTTPS. The existing Docker build supplies React.
5. In the Mac's private `~/.local/share/balagh/production-runtime.env`, use
   `BALAGH_EMBEDDING_MODEL_DIR` for the pinned cached model. Match the
   approved `CITIZEN_LIFECYCLE_ENABLED` setting on both runtimes for managed
   ingestion and staff search. The Mac's `--enable-workflow` launcher argument
   corresponds to Render's `REPORT_WORKFLOW_ENABLED`. It also enables
   background duplicate scans. Without E5, scoped deterministic ranking
   remains available. Keep RunAtLoad and KeepAlive false. Start manually
   with `balagh-worker start`, check `balagh-worker status` and verify
   a fresh sample in staff administration. Stop with `balagh-worker stop`.
6. Verify the normal report path with an approved synthetic report and
   confirm immediate receipt, queue visibility, review and worker notification.
   Check an interruption, a repeated confirmation and sign-out. Record warm
   webhook p95 separately from cold start and client-visible delivery latency.
7. Gate each provider separately. Report analysis requires an approved
   timezone-aware ISO 8601 `REPORT_ANALYSIS_FROM` on both runtimes,
   `REPORT_ANALYSIS_ENABLED=true` on both, and the administrator's municipal
   setting. The cutoff applies to report analysis only. Review historical
   media and outstanding Q&A jobs before enabling any other consumer.
   Keep the Groq key on the Mac except for independently approved Render ASR.
   Review public content, English answer instructions, provider terms and limits
   before activating citizen answers. Run approved synthetic question, missing
   evidence, retired source and provider failure scenarios before public use.

The Telegram command menu can include `start`, `report`, `language`, `help`
and `cancel`. Add `track` only with tracking and `ask` only with Q&A.
Use `/info REFERENCE` from an information request notification. No webhook
registration is required for these commands. Confirm the configured public
bot still matches the website's Telegram links at cutover.

**Historical rollout, 7 December 2026.** Production is at `0006` with both
upgrade audit records verified. The owner approved these two migrations without
a fresh backup. Deploy the reviewed `fix/17-pilot-reliability` commit manually on
the existing Render web service. Keep `REPORT_WORKFLOW_ENABLED=false` there and
keep `--enable-workflow` out of the Mac agent until both runtimes have passed the
rollout checks. The workflow-compatible build recognizes head `0006` while the
flag is off. Keep the existing Telegram webhook and runtime credentials in place.

## 1. Inspect the intended database

In Supabase **Connect → Session pooler**, copy the port 5432 connection details
into the ignored local configuration. Download the CA from **Database → Settings →
SSL Configuration**. Load `DATABASE_URL` explicitly into the operator shell
with the SQLAlchemy scheme `postgresql+psycopg://`, `sslmode=verify-full`, and
`sslrootcert` set to the absolute local CA path. The login in the pooler DSN
ends in `.<project-reference>`. Keep passwords URL-encoded and avoid shell
tracing and terminal arguments that include credentials.

After read-only approval, run these from `backend/` with the locked migration group
installed. The preflight validates the Session Pooler target and confirms
`transaction_read_only=on` before reading catalogs.

```sh
uv sync --locked --group migrations
uv run --no-sync python -m balagh.pilot_preflight --project-ref <project-reference>
uv run --no-sync alembic -c ../supabase/alembic.ini heads
uv run --no-sync alembic -c ../supabase/alembic.ini -x deployer=local-review upgrade 0004 --sql
```

Compare the sanitized inventory, role capabilities, and ledger with the expected
baseline or known release state. Resolve any drift or reserved role name
collisions before applying revisions. Check that the owner can create roles and
own application objects and that Supabase enforces SSL from the pooler to the
database. Changing SSL enforcement can disconnect existing clients and needs
approval. Confirm a recent backup and a separate plan for Storage objects.
Record the recovery point and rehearsal results privately.

## 2. Release schema and initialize the municipality

After approval, run with the explicitly loaded owner connection and a single
operator. Keep the migration connection off Render and out of startup scripts.

```sh
uv run --no-sync alembic -c ../supabase/alembic.ini -x deployer=<operator-id> upgrade 0004
uv run --no-sync python -m balagh.pilot_preflight --project-ref <project-reference>
```

Verify the sole head and one upgrade audit event per applied revision in **public**
`audit_logs`. Use an operator-approved role provisioning session after
`0004`. Create separate `balagh_api_login` and `balagh_worker_login` roles and grant
membership only in `balagh_api` and `balagh_worker`, respectively. Use a trusted
interactive PostgreSQL shell with `\password` to enter distinct generated
passwords without typing them into SQL. The new logins should have no ownership,
`BYPASSRLS`, role creation, or schema creation privilege.

```sql
CREATE ROLE balagh_api_login LOGIN IN ROLE balagh_api;
CREATE ROLE balagh_worker_login LOGIN IN ROLE balagh_worker;
```

Load the explicit native PostgreSQL DSN for the owner in the trusted operator
shell as `PROCESSING_DATABASE_URL` while running the catalog and first-admin
commands. Confirm the approved municipality code or ID when prompted. Use the
returned ID as the web service's `INTAKE_MUNICIPALITY_ID`. Both commands audit
their writes. The catalog command accepts the same manifest on retry and refuses
to overwrite a differing configuration.

```sh
uv run --no-sync python -m balagh.pilot --operator <operator-id> bootstrap /path/to/pilot.json
uv run --no-sync python -m balagh.staff.bootstrap <municipality-uuid> <username> "<name>"
```

The private JSON manifest has `code`, `name`, and a `categories` object with keys
`roads`, `water`, `waste`, and `street-lighting`. Each category has its Arabic
`name`, municipality-approved `review_target_hours` and
`resolution_target_hours`, and `departments` as an array of department names.
`requires_evidence` defaults to false. Use the municipality's approved values.

In Supabase **Storage → New bucket**, create `balagh-private-media` as private.
Set a 5 MiB file limit and allow `image/jpeg`, `image/png`, and `image/webp`.
Check that `storage.objects` policies do not grant browser roles access to this
bucket. Create separate secret keys for the API and worker in **Settings → API
Keys**. These keys have elevated project privileges. Store them server-side.

### Release an initialized pilot database

For the staff detail fix, rehearse `0004 → 0005 → 0004 → 0005` on disposable
PostgreSQL 17. Review the generated `0004:0005` upgrade SQL and the recovery
evidence before any release. With separate approvals, deploy the compatible
application release, then apply `upgrade 0005` with the explicitly selected
migration DSN and `-x deployer=<operator-id>`. Verify the sole head is `0005`,
the upgrade audit event exists, and the restricted API login can open an
authorized report with and without a photo. The compatible web release accepts
both revisions for readiness. Readiness at `0004` alone does not certify detail
access. Keep a compatible application image available for rollback. An older
web image expects exactly `0004`. If reverting that far, review the impact of
reverting the grant first through the authorized migration process.

### Enable the staff workflow as a separate release

Keep `REPORT_WORKFLOW_ENABLED=false` initially. Deploy the workflow-compatible
web image and upgrade the Mac worker before permitting new status jobs. With
separate operator approval, apply revision `0006`, verify the head and audit
event, and then enable `REPORT_WORKFLOW_ENABLED=true` on Render and add
`--enable-workflow` to the Mac worker's private LaunchAgent. A release with the
workflow enabled requires `0006` for readiness. The earlier `0005` worker can
send the wrong message for new status jobs, so keep a `0006`-compatible worker
available once those jobs are possible. To pause new actions, disable the
workflow flag and leave the compatible worker draining the queue. Once workflow
records exist, use a forward repair because the downgrade refuses to discard them.

An administrator reviews and routes unassigned intake. Department heads and
employees retain their existing scope. Staff request additional information with
a citizen-safe question. The citizen sends `/info <reference>` in the same
private bot chat and replies to the prompt. Pre-existing reports without an
information deadline stay open until staff send a request. New information
requests expire after seven days unless the approved municipal
`information_wait_days` override applies. The worker handles expiration.
Category flags that require before/after evidence block resolution in this slice.
Revision 0007 adds scoped evidence upload and staff decisions on citizen reopening
requests. Duplicate linking remains a separate workflow.

## 3. Start the Render web service and Mac worker

Use one manually configured **Render Free Docker Web Service** pinned to the
reviewed commit. Use the repository root, `./Dockerfile`, the default `CMD`,
`/api/v1/health` for Render's health check, and disable auto-deploy. The image
serves React and FastAPI from the same HTTPS origin. The older Blueprint still
describes paid services. Confirm the service is managed manually before changing
or retiring that Blueprint.

| Setting | Where to set it |
| --- | --- |
| `PROCESSING_DATABASE_URL` | Render uses `BALAGH_API_DATABASE_URL` from the private runtime file. Use the native Session Pooler DSN, with `sslmode=verify-full&sslrootcert=/etc/secrets/supabase-ca.crt`. Upload the CA under **Environment → Secret Files** as `supabase-ca.crt`. The Mac worker uses its own login and absolute local CA path. |
| `SUPABASE_URL`, `SUPABASE_SECRET_KEY`, `PRIVATE_MEDIA_BUCKET` | Render uses the existing Production project URL, dedicated API key, and `balagh-private-media`. |
| `TELEGRAM_BOT_TOKEN` | Render and Mac. Keep it private. |
| `TELEGRAM_WEBHOOK_SECRET` | Web and operator shell. Generate a dedicated random URL-safe secret. |
| `TELEGRAM_ALLOWED_USER_IDS` | Leave unset for the public pilot bot. |
| `INTAKE_MUNICIPALITY_ID`, `ALLOWED_ORIGINS`, `SESSION_SECRET` | Web. Use the bootstrap ID, exact public HTTPS origin without trailing slash, and a generated session key of at least 32 characters. |
| `DURABLE_PROCESSING_ENABLED`, `STAFF_REVIEW_ENABLED` | `true` on Render. |
| `USE_FIXTURE_ADAPTERS`, `REPORT_ANALYSIS_ENABLED` | `false` on Render and Mac. Keep hosted provider variables unset. |

The image supplies `WEB_DIST_DIR` and builds the frontend with
`VITE_API_BASE_URL=/api/v1`. Render supplies `PORT`. Verify the web's
`/api/v1/ready`, staff sign-in, queue, detail and deep links. Check that anonymous
access cannot read the bucket. Keep the web SHA, worker SHA, schema head and
rollback candidates in the private release record.

### Control the local worker manually

In a fixed reviewed checkout, run `uv sync --locked` from `backend/`. The launcher
reads `BALAGH_WORKER_DATABASE_URL` from the existing mode-`600` runtime file in
`~/.local/share/balagh/` and Telegram and Supabase values from the ignored `.env`.
Use `BALAGH_WORKER_STORAGE_KEY` in the runtime file for the dedicated worker key.
The existing local legacy Storage key is a compatibility fallback. Run the
offline check from the repository root with the public origin and project ref.

```sh
backend/.venv/bin/python -B ops/local-worker/start.py \
  --origin <https-origin> --project-ref <project-reference> --check
```

Copy `ops/local-worker/org.balagh.worker.plist` into `~/.local/share/balagh/`.
Fill in the absolute checkout and private directory paths, HTTPS origin, and
project reference. Keep the private directory mode `700` and the plist mode
`600`. Check it with `plutil -lint`. This location is outside the files macOS
loads at login. `RunAtLoad` and `KeepAlive` are both off. The local
`balagh-worker` command runs `ops/local-worker/control.py` using the checkout's
Python. Stop any legacy Terminal worker before starting the LaunchAgent.

```sh
balagh-worker start
balagh-worker status
balagh-worker stop
```

Use `start.py` without `--check` to run in the foreground and Ctrl-C to stop it.
The foreground launcher and LaunchAgent share a process lock. `balagh-worker
stop` unloads the agent and gives the worker up to 60 seconds to shut down.
After Mac login or a worker crash, run `start` when you want processing to
resume. Power-off, logout, or sleep delays queued work. Check
`worker_poll_succeeded` after startup and after resuming Wi-Fi. The `worker.jsonl`
log rotates in the private directory. Check `worker-launch.stderr` for launch
failures. Investigate a missing successful poll for two minutes while the worker
should be online, a due receipt older than five minutes, or a new dead receipt.

### Rehearse recovery and measure latency

Keep daily encrypted backups in an approved private location independent of the
Production project. Separately back up media objects and retain a manifest with
their keys and checksums. A database backup preserves Storage links, while the
object backup preserves the actual files. For a separately approved logical
backup, use the PostgreSQL 17 client and an operator-only `PGSERVICE` with TLS
verification and credentials in mode-`600` files. In a private backup directory,
run `pg_dump --format=custom --schema=public --file=balagh.dump` and verify with
`pg_restore --list balagh.dump`. If the approved backup source cannot be read,
stop and resolve access before opening the pilot more broadly.

Restore into an empty disposable database with the required passwordless runtime
groups created in advance. If the archive creates `public`, remove the empty
default `public` schema from the disposable database first. Use
`pg_restore --exit-on-error --no-owner` with an
explicit disposable destination. Restore object copies into separate private
storage and compare report-to-object links and checksums. Record the elapsed
restore time and the age of the recovery point against the one-business-day RTO
and 24-hour RPO. Keep Production writes and access policies out of recovery drills.

Keep cold and warm webhook samples separate. Use `telegram_processed` and
`telegram_retry` timings to distinguish connection, transaction body, and
transaction exit. Use callback-acknowledgment timings for spinner behavior and
`job_finished.job_age_ms` for durable delivery. Never log Telegram request bodies,
cookies, signed URLs, report text, or credentials.

## 4. Register the real bot and verify

In `@BotFather`, run `/setcommands`, choose the existing bot, and enter:

```text
start - بدء بلاغ جديد أو متابعة المسودة
cancel - إلغاء مسودة البلاغ الحالية
```

Use the trusted shell and privately loaded Telegram token and webhook secret.
Run the status command first. This shows whether the bot already has a webhook,
whether it matches the target, its pending count, and last error time. If the
existing webhook is unexpected, coordinate with its owner before proceeding.

```sh
uv run --no-sync python -m balagh.processing.telegram_ops status --bot <bot-username> --origin <https-origin>
uv run --no-sync python -m balagh.processing.telegram_ops set --bot <bot-username> --origin <https-origin> --confirm-bot <bot-username>
```

Use `--previous-origin` when replacing an expected previous Balagh webhook.
The command registers `/telegram/webhook` for messages and callback queries and
preserves pending updates. After registration, confirm the status and exercise
text, photo, location, confirmation, cancel/resume, and reference delivery.
Check private media access, the staff queue, and restart recovery. Measure p95
for non-AI webhook requests against the SRS 2-second target.

If required, use the `rollback` command with the same bot and cutover origin.
Supply `--previous-origin` and load that origin's webhook secret privately to
restore an earlier Balagh deployment. With no previous origin, rollback removes
the webhook and keeps pending updates. Restore a compatible Render commit as
needed. Preserve the database and queue. Telegram may deliver a duplicate
reference if it accepted a send whose outcome could not be recorded.

Keep public intake behind the owner-approved pilot admission and data-handling
policy. Database changes, infrastructure actions, and live verification results
belong in the private release record. Public GitHub records should omit credentials,
test user IDs, signed URLs, report content, and copies of the private SRS.

## Historical rollout to 0008 and Groq configuration

[Issue #21](https://github.com/M7mdNassar/Balagh/issues/21) adds revisions 0007
and 0008. Keep both web and Mac Worker on the reviewed release before enabling
new flags. The public Telegram webhook remains `/telegram/webhook`.
The application serves the same React image and FastAPI service as before.
Render's Docker settings and health check remain as described in section 3.

1. Publish and review the release. Record the deployer and approved recovery
   point. With an authorized Production migration DSN, identified target and
   verified current head 0006, run the Alembic command below once. Confirm a
   single head 0008, both migration audit records, RLS and restricted API/worker
   access. 0008 uses the existing vector extension or installs it in
   `extensions`. Check extension availability during the metadata preflight.
   An unavailable extension or an unexpected head blocks the migration.
2. Deploy the reviewed commit in **Render → balagh-web → Manual Deploy**. Keep
   new flags false for the first health, readiness, staff and Telegram checks.
   Keep the existing restricted API DSN, CA, webhook and private Storage settings.
3. Stop the Mac Worker, update its existing checkout to the same reviewed
   commit and sync the environment. Run the offline launcher `--check` from
   section 3, then start with `balagh-worker start`. Confirm
   `balagh-worker status` and check the private log for `worker_poll_succeeded`.
   Use `balagh-worker stop` when finished. The same on-demand LaunchAgent and
   private runtime file are used.
4. After both components are compatible, enable the reviewed workflow as
   needed using `REPORT_WORKFLOW_ENABLED=true` on Render and the existing
   `--enable-workflow` LaunchAgent argument. Enable
   `CITIZEN_LIFECYCLE_ENABLED=true` on Render for tracking, public resolution
   summaries, reopening, evidence and municipality administration. Confirm
   that `/track` in Telegram opens only the requesting citizen's reports.
   If maintaining the BotFather menu, keep `start - ابدأ استخدام بلاغ` and
   `cancel - إلغاء مسودة البلاغ`. Add `track - متابعة بلاغاتي` after tracking
   is enabled. Add `ask - استفسار البلدية` only after the Q&A checks.
5. Approve hosted data processing separately. Rehearse Arabic text and an
   offline Worker first. Use synthetic inputs to check each hosted capability
   independently. Confirm API-side voice transcription keeps the text fallback
   and that slow Worker-side AI jobs leave receipts available for delivery.

```sh
cd backend
uv sync --locked --group migrations
uv run --no-sync alembic -c ../supabase/alembic.ini -x deployer=YOUR_OPERATOR_ID upgrade 0008
uv run --no-sync alembic -c ../supabase/alembic.ini current
```

Use the private ignored `.env` for the approved TLS-verified operator
`DATABASE_URL` in `postgresql+psycopg://` form and the existing Telegram
and Supabase operator inputs.
Render and the worker continue to use their restricted runtime logins. New
flags default to false. The existing secret file in Render holds only the
Supabase CA. No frontend or Supabase settings receive a Groq key.

| Setting | Where and when |
| --- | --- |
| `APP_BASE_URL=https://balagh-web.onrender.com` | Render when tracking is enabled. Use the current service origin if it changes. The Mac launcher gets this from its existing `--origin` argument. |
| `ALLOWED_ORIGINS=https://balagh-web.onrender.com` | Render. Retain the exact approved HTTPS origin for staff and citizen writes. |
| `CITIZEN_LIFECYCLE_ENABLED=true` | Render after 0007 and the release smoke checks. |
| `WEBSITE_AUTH_TOKEN_TTL_SECONDS=180` | Optional Render override for the short-lived, single-use tracking link. Effective maximum is five minutes. |
| `GROQ_ASR_ENABLED=true` and `GROQ_API_KEY` | Render only when Arabic hosted ASR is approved. Voice is sent to Groq `whisper-large-v3-turbo`. |
| `GROQ_VISION_ENABLED=true` and `GROQ_API_KEY` | Mac private `~/.local/share/balagh/production-runtime.env`, after photo processing is approved. Groq receives resized photos with metadata removed for `qwen/qwen3.8-27b`. |
| `REPORT_ANALYSIS_ENABLED=true` | Render **and** Mac private runtime file after report analysis is approved. Only the Mac needs `GROQ_API_KEY` for Groq `openai/gpt-oss-20b`. Suggestions remain advisory. |
| `CITIZEN_RAG_ENABLED=true` | Render and Mac private runtime file after the steps below. Mac also needs `GROQ_API_KEY` and `BALAGH_EMBEDDING_MODEL_DIR`. Groq `openai/gpt-oss-120b` only receives the question and retrieved approved excerpts. |
| `USE_FIXTURE_ADAPTERS=false` | Render and Mac throughout Production. |

Free-tier limits and possible costs depend on the Groq account and model
availability. Inspect the account limits and data controls before activating
a capability. Citizen descriptions and images can contain sensitive information.
Approve the relevant data handling before enabling hosted inference. Launching
the Mac Worker resumes due jobs. The off interval delays photos, analysis,
question answers and notifications. Telegram delivery can be repeated after an
interruption between sending a reply and recording its delivery.

### Install the local E5 encoder and index approved public sources

Run `uv sync --locked --group embeddings --group migrations` from `backend/`
in the Mac Worker's checkout. Download the two pinned public model files once.
The encoder verifies their SHA-256 digests, loads once per Worker and uses the
same normalized 384-dimensional vectors and matching model version at indexing
and retrieval.

```sh
model_dir="$HOME/.local/share/balagh/models/multilingual-e5-small"
mkdir -p "$model_dir"
model_source='https://huggingface.co/intfloat/multilingual-e5-small/resolve/614241f622f53c4eeff9890bdc4f31cfecc418b3'
curl --fail --silent --show-error --location "$model_source/tokenizer.json" --output "$model_dir/tokenizer.json"
curl --fail --silent --show-error --location "$model_source/onnx/model.onnx" --output "$model_dir/model.onnx"
```

Set `BALAGH_EMBEDDING_MODEL_DIR` to that absolute Mac directory in the private
Worker environment file. Install the municipality prompt outside the Git
checkout. The Worker reads this file once before claiming Q&A jobs.

```sh
install -d -m 700 "$HOME/.local/share/balagh/knowledge/jenin"
install -m 600 knowledge_base/jenin/config/00_system_prompt.md \
  "$HOME/.local/share/balagh/knowledge/jenin/00_system_prompt.md"
```

From `backend/`, use the ignored `.env` for the authorized operator
`DATABASE_URL`. The CLI also reads the existing private Worker environment
for the municipality ID and model directory. Apply this command only to the
intended approved database.

```sh
uv run --no-sync python -m balagh.knowledge --jenin ../knowledge_base/jenin
# To withdraw an approved document by its published key
uv run --no-sync python -m balagh.knowledge --withdraw source-key
```

The importer reads the explicit list of seven reviewed editions and the
active source registry. The three configuration files serve as references or
the Worker prompt and do not enter the index. Review changed editions and
update the approved source selection and fingerprints before reindexing.
The starter publication excludes unconfirmed figures and schedules, hypothetical
Balagh statuses, and guidance tied to the unavailable community participation
source. General and Balagh-specific guidance keeps its own attribution.
Generic explicitly approved Markdown can still be imported with
`--root /absolute/approved-documents --manifest /absolute/public-manifest.json`.
Use `valid_from` and exclusive `valid_until` when applicable, expressed as
Jenin calendar dates.

The database stays at revision 0008. The existing municipality `app_config`
publication registry records approval, audience, source attribution, and
validity for each indexed chunk. The existing pgvector tables and queue remain
authoritative. Index changes take effect atomically, and superseded chunks for
the selected document are retired without affecting other sources. Omission does
not withdraw a published source. Withdraw retired sources explicitly.

For Q&A, set `GROQ_API_KEY=YOUR_KEY` and `CITIZEN_RAG_ENABLED=true` in
`~/.local/share/balagh/production-runtime.env`. Restart the Mac Worker with
`balagh-worker stop` and `balagh-worker start`. After deploying the same
release, set `CITIZEN_RAG_ENABLED=true` on Render. Render needs no Groq key for
Q&A. Rehearse `/ask` with an approved question, an unrelated question,
and an offline Worker before inviting citizens.

### Validate Telegram responsiveness

The latency change requires the updated backend lockfile on both runtimes.
No migration, new environment variable, hosting, model or webhook change is
required. After approval the owner deploys the merged SHA on Render and
checks health and readiness. On the Mac, stop the manual worker before
updating the pilot checkout to the same SHA. Run
`uv sync --locked --group migrations --group embeddings` from `backend/`
before manual start. Keep automatic closure disabled.

1. With a synthetic account, time the first interaction after inactivity
   separately from warm start, new report and category navigation. Match
   `telegram_callback_acknowledgement` and `telegram_processed` by
   `request_id`. Compare `duration_ms` through intake with `webhook_ms`
   through the final ASGI response body. `db_connect_ms` includes checkout,
   connection validation and any new connection. Review transaction body
   and exit, `edit_ms`, and `delivery=edit_fallback`. A device observation
   is required to measure the actual visible Telegram transition.
2. For one approved public question, use `knowledge_attempt` by
   `question_id` and attempt. `due_wait_ms` uses the database clock from
   eligibility, including possible enqueue transaction and backlog time.
   `claim_ms` includes initial authorization. Review `embedding_ms`,
   `retrieval_ms`, `groq_ms`, `citation_ms`, `telegram_ms` and total
   attempt `duration_ms`. Stage timings and database totals overlap.
   A cached retry should have no second generation time.
3. Review `database_pool` counters emitted on demand at most once per
   minute per pool. Compare checkout requests, connection creations,
   wait times, errors and session headroom with Supabase metrics.
   Polling faster increases idle query frequency. Keep retries and leases
   intact if tuning the interval. For a regression, restore the previous
   compatible release on both runtimes with its matching lockfile.
4. Aim for warm callback acknowledgement under 300 ms, visible warm menus
   under one second, warm E5 under 100 ms, average idle queue wait under
   500 ms and typical grounded answers in 3–5 seconds. Compare sufficient
   ordinary traffic against §13 webhook and retrieval p95 targets of two
   seconds. One synthetic walkthrough cannot establish percentiles.
