# Production pilot runbook

This release covers one municipality, Telegram report intake and reference delivery,
and authorized staff review at `/staff`. Approval to prepare the code is separate
from approval for remote inspection, GitHub publication, database changes, Render
deployment, webhook cutover, or hosted AI. Use synthetic reports for the first
live rehearsal.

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

## 3. Start the Render services

After deployment approval, connect the reviewed `main` commit in a Render
Blueprint using `render.yaml`. The web service hosts React at the same HTTPS
origin as the API. The separate worker polls PostgreSQL without a public port.
Both use the paid 512 MB instance class. Check actual memory use with concurrent
logins and media before expanding the pilot. Auto-deploy is off.

| Setting | Where to set it |
| --- | --- |
| `PROCESSING_DATABASE_URL` | Both services with separate Session Pooler logins and native `postgresql://` DSNs. Set `sslmode=verify-full&sslrootcert=/etc/secrets/supabase-ca.crt`. Mount the CA named `supabase-ca.crt` under **Environment → Secret Files** in both. |
| `SUPABASE_URL`, `SUPABASE_SECRET_KEY`, `PRIVATE_MEDIA_BUCKET` | Both services. Use the Supabase project URL, the appropriate server key, and `balagh-private-media`. |
| `TELEGRAM_BOT_TOKEN` | Both services. Retrieve the existing bot's API token under `@BotFather` → `/mybots`. |
| `TELEGRAM_WEBHOOK_SECRET` | Web and operator shell. Generate a dedicated random URL-safe secret. |
| `TELEGRAM_ALLOWED_USER_IDS` | Web. Use the numeric test account IDs, comma-separated. A blank list admits any private chat. Start with a populated list. |
| `INTAKE_MUNICIPALITY_ID`, `ALLOWED_ORIGINS`, `SESSION_SECRET` | Web. Use the bootstrap ID, exact public HTTPS origin without trailing slash, and a generated session key of at least 32 characters. |
| `APP_BASE_URL` | Worker. Use the public landing URL included with the report reference. |

The Blueprint enables intake and staff review. Leave hosted AI configuration
unset initially. The image supplies `WEB_DIST_DIR` and builds the frontend with
`VITE_API_BASE_URL=/api/v1`. Render supplies `PORT`. Verify the web's
`/api/v1/ready`, staff sign-in and deep links, and independent worker startup.
Before webhook cutover, check that anonymous access cannot read the bucket.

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
