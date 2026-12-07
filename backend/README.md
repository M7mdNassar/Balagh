# API and worker

From this directory, install the Python 3.12 project with `uv sync --locked`. The source package contains both process entry points. The public liveness probe returns only `{"status":"ok"}`. Integration credentials are unnecessary for these processes.

```sh
uv run --locked uvicorn balagh.main:app --host 127.0.0.1 --no-access-log
```

Use a separate terminal, also in this directory, for the worker. The pilot targets Linux hosting and POSIX development environments. SIGINT and SIGTERM wake the idle worker and allow a clean exit.

```sh
WORKER_MODE=1 uv run --locked python -m balagh.worker
```

Application lifecycle messages use JSON on stderr. The launch command disables URL access logging to keep private URL parameters out of logs. The entry point selects the process. The worker-mode flag is a typed deployment setting.

## Verification

```sh
uv sync --locked --group migrations
uv run --no-sync ruff format --check . ../supabase/migrations
uv run --no-sync ruff check . ../supabase/migrations
uv run --no-sync mypy
uv run --no-sync pytest -q
uv run --no-sync alembic -c ../supabase/alembic.ini heads
```

Use the project's lockfile in CI and development. The OpenTelemetry upper bound preserves the logger interface used by the locked FastAPI release. Recheck the health test and live endpoint before changing it. The migration group isolates Alembic and the PostgreSQL driver from application startup. See the [migration guide](../supabase/README.md).

The staff detail permission repair is in `0005`. To exercise the separate staff
workflow locally, migrate a disposable database through `0006` and set
`REPORT_WORKFLOW_ENABLED=true` for the API and worker. The staff report workflow
endpoint exposes scoped actions and the current report version. Assignment and
status writes use that version, staff authorization, and CSRF. Their history,
audit, and notification writes are transactional. Keep the flag off for
Production until the approved worker and schema are ready.

## D3–D4 intake and worker

`POST /telegram/webhook` is the secret-validated Telegram integration endpoint. The
API and worker use the same application code and a shared PostgreSQL database.
`DURABLE_PROCESSING_ENABLED` defaults to false, keeping health checks and the idle
worker available without integration credentials. Use an explicit
`PROCESSING_DATABASE_URL` (a native PostgreSQL DSN), an active
`INTAKE_MUNICIPALITY_ID` with configured categories, and private Telegram and
Storage settings from the root environment example. The migration DSN remains
separate. Keep both credentials in server configuration.

`ASR` and `Vision` expose typed media results. The local suite injects
deterministic ASR/VLM and Telegram/Storage doubles. `USE_FIXTURE_ADAPTERS` is
only for a controlled synthetic rehearsal. Without it, ASR offers text fallback
and VLM jobs report that the provider is unconfigured. Hosted providers and live
media use require a separate provider and data-handling decision.

The accepted inputs are text, Telegram Ogg/Opus voice up to 60 seconds and 5 MiB,
and up to three single-frame JPEG/PNG/WebP photos of at most 5 MiB and 16
megapixels apiece. Pillow performs bounded decoding instead of trusting MIME or
magic bytes alone. Media downloads are bounded and use fixed upstream hosts.
Source audio is processed in memory. A failed ASR attempt may hold a Telegram
file reference transiently for retry. No audio retention policy is enabled.
Storage contains private originals, and image descriptions are advisory and
separate from citizen text. Review metadata stripping and provider retention
before transmitting real citizen media to a hosted provider.
[Pillow decoding and limits](https://pillow.readthedocs.io/en/stable/reference/Image.html)

Run integration tests from this directory with:
```sh
uv sync --locked --group migrations
BALAGH_PG17_BIN=/path/to/postgresql-17/bin uv run --no-sync pytest -q
```

The fixture starts disposable PostgreSQL clusters over private Unix sockets and
runs the webhook through FastAPI. It supplies its own local DSN and stubs all
outbound services. With `BALAGH_PG17_BIN` unset, local runs skip the integration
cases. GitHub Actions installs PostgreSQL 17 and requires the fixture binaries.

### Delivery and operations

A citizen must send `/start` before opening their first draft. Photos uploading
concurrently can join the same media step up to the three-photo cap. A written
location needs a named area or landmark. The clarification prompt gives the
citizen an explicit example. Uncertain text remains `NEEDS_INFORMATION`.

Report confirmation commits the report, history, attachments, draft state, and
reference notification atomically. Notification recipients are constrained to
the report owner, and the worker loads the reference from the report itself. FastAPI attempts to create image jobs after
sending the webhook response. The worker reconciles committed attachments
missing jobs with the same stable key. Chat prompts use Telegram's webhook
response mechanism, with a separate callback acknowledgement. A lost prompt can
be regenerated with `/start`. The submission reference and expiry notice go
through the durable notification worker. [Telegram Bot API](https://core.telegram.org/bots/api)

Workers claim due rows in short transactions and run network calls outside the
transaction. Each lease token fences result writes. Notifications get an initial
attempt and retry delays of five and ten minutes by default. A larger upstream
rate-limit delay takes precedence. If Telegram accepts a send and the worker
loses the response before recording it, the retry can send a duplicate.

Use the following queries with authorized read-only database access to watch
due queues, expired leases, dead letters, and completed image-job latency:

```sql
SELECT status, count(*), min(next_attempt_at) FILTER (WHERE next_attempt_at <= now())
FROM public.notification_jobs GROUP BY status;
SELECT count(*) FROM public.notification_jobs WHERE lease_expires_at <= now();
SELECT status, count(*), min(run_after) FILTER (WHERE run_after <= now()),
       percentile_cont(0.95) WITHIN GROUP (ORDER BY last_duration_ms)
FROM public.ai_jobs GROUP BY status;
SELECT count(*) FROM public.ai_jobs WHERE lease_expires_at <= now();
SELECT delivery_result, error_class, count(*) FROM public.notification_logs
WHERE created_at >= now() - interval '24 hours' GROUP BY delivery_result, error_class;
```

For an authorized operator, requeue a dead notification from a trusted server
shell using `uv run --locked python -m balagh.processing.ops <job-id> --operator <operator-id>`.
Verify the runtime database target first. The command retains the job's
deduplication key and prior attempts and writes an audit event. It is unavailable
via public HTTP.

Before a separately approved staging rehearsal, verify the private Storage
bucket and the server role's grants, register a dedicated test bot and HTTPS
webhook, and configure approved real providers if exercising live ASR/VLM.
Exercise transcript edit, retry/fallback, three photos, ambiguous location,
duplicate confirmation, worker restart, and delivery failure. Record the p95
webhook acknowledgement for non-ASR input separately from provider latency.

## D5–D6 staff review and report analysis

For the local review flow, apply revision `0003` to a disposable PostgreSQL 17
database using the [migration guide](../supabase/README.md). Point
`PROCESSING_DATABASE_URL` at that database and set `STAFF_REVIEW_ENABLED=true`,
a server-only `SESSION_SECRET` of at least 32 characters, and
`ALLOWED_ORIGINS=http://localhost:5173`. The Vite server proxies `/api/v1`
to FastAPI on `127.0.0.1:8000`. Open `http://localhost:5173/staff`. Deploy
the staff UI and API behind the same HTTPS origin and put that exact origin
in the backend allowlist.

Seed a synthetic municipality and reports locally. Create its first
administrator from a trusted terminal. Confirm the target municipality in the
prompt. The password is read interactively and the creation is audited.

```sh
uv run --locked python -m balagh.staff.bootstrap <municipality-uuid> <username> "<name>"
```

For fixture analysis, set `REPORT_ANALYSIS_ENABLED=true` and
`USE_FIXTURE_ADAPTERS=true` on the API and worker. Set the municipality's
`app_config` key `report_analysis_enabled` to JSON `true` in your **local
fixture**. Run `uv run --locked python -m balagh.worker`. Existing reports with
no analysis become eligible once their image jobs reach terminal states. The
analysis worker can run with Telegram disabled when the database already has
synthetic committed reports. The fixture adapter is for synthetic data.

Staff read `/api/v1/staff/reports` and its detail, analysis and suggestions
subresources. Send a UUID in `Idempotency-Key` when posting to the report's
`reanalyze` endpoint. Staff writes require the session cookie, an allowed
Origin and the `X-CSRF-Token` returned by login or `/api/v1/auth/me`.
Application sessions expire after eight hours and are revoked on logout.
The login throttle is process-local. Ingress rate limiting remains a staging
configuration item.

Employee review is limited to assigned reports. Employees can dismiss routine
suggestions. A department head or municipal administrator can decide a
critical suggestion within scope and apply an eligible category or priority
change. Category corrections preserve the existing report assignment and
deadline. Department and location outputs stay advisory. When any newer
analysis exists, older suggestions remain readable with their decisions and
cannot be applied or dismissed. The administrator queue includes unassigned
reports. Suggestion decisions write an audit record and leave Telegram
notifications to the workflows that create those events.

Analysis is opt-in and supports deterministic fixtures in this phase. Select
and approve hosted providers, permitted fields, retention, and budget before
adding a hosted adapter. The worker reuses completed node results from
PostgreSQL. It clears temporary input snapshots on terminal publication and
keeps actionable results, evidence pointers, attempt counts and provenance.
External LangGraph tracing is disabled.
