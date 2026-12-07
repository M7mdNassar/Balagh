# Production pilot runbook

This release covers one municipality, Telegram report intake and reference delivery,
and authorized staff review at `/staff`. Approval to prepare the code is separate
from approval for remote inspection, GitHub publication, database changes, Render
deployment, webhook cutover, or hosted AI. Use synthetic reports for the first
live rehearsal.

**Current rollout, 7 December 2026.** Production is at `0006` with both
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
Evidence upload, citizen-initiated reopening, and duplicate linking have their
own later workflow requirements.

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
