# PostgreSQL 17 and Alembic

Alembic owns the Balagh application schema. The Supabase CLI SQL migration and seed runners are disabled. The initial pre-foundation inventory found PostgreSQL 17.12, Supabase-managed objects, and no Balagh schema or revision ledger. Revision `0001` follows the owner-approved fresh baseline. PostgreSQL 17 is also the local target.

## Verify on a disposable database

Run from `backend/` using Python 3.12, uv and native PostgreSQL 17 binaries. The test fixture initializes a UTF-8 cluster on a private Unix socket, uses a disposable connection and shuts it down after each test. It overrides `DATABASE_URL` and never needs the root `.env`.

```sh
uv sync --locked --group migrations --group embeddings
BALAGH_PG17_BIN=/path/to/postgresql-17/bin uv run --no-sync pytest -q
uv run --no-sync alembic -c ../supabase/alembic.ini heads
uv run --no-sync alembic -c ../supabase/alembic.ini -x deployer=local-review upgrade head --sql
```

Expect one head, `0017`. PostgreSQL 17 needs pgvector and pg_trgm available for the release tests. Revision 0016 adds a NOLOGIN analytics role and grants the API permission to select that role for a read-only transaction. Review the [release instructions](../docs/PRODUCTION_PILOT.md) before any remote operation. Offline rendering makes no connection. For manual online commands, point the process environment's `DATABASE_URL` explicitly to a disposable local database using the SQLAlchemy `postgresql+psycopg` driver. With that target, use `-x deployer=<operator-id> upgrade head`, `-x deployer=<operator-id> downgrade base`, then the upgrade command again. Verify the target before each online command. When the process environment leaves `DATABASE_URL` unset, the Alembic environment reads the root `.env`, which may contain a remote connection.

## Schema and audit decisions

- Municipality-scoped composite foreign keys protect ownership, including the citizen of a conversation's active draft or awaited report. FastAPI continues to own role, department, assignment and lifecycle authorization.
- Application tables and the Alembic ledger enable RLS. The baseline revokes table grants from browser roles when those roles exist. Backend connection roles and private Storage provisioning require deployment review.
- The report nonce and Telegram update ID are separate deduplication keys. Drafts have one active row per citizen enforced by a partial unique index. The intake service will close expired or completed drafts and clear the conversation pointer transactionally. Draft attachment metadata supports restart recovery and stores private object paths.
- Report status and assignment history and audit events reject updates, deletes and truncates. Migration `0001` records its revision, explicit operator identifier and authenticated database role in `audit_logs` in the same transaction. The initial downgrade locks the baseline tables and refuses populated databases. On an empty rehearsal database it removes the initial audit row with the table, so keep rehearsal evidence separately.
- The database accepts `UNKNOWN` for unresolved location confidence. Each municipality can define its own non-secret `app_config` values. Draft expiry at 30 minutes, expired-draft support retention for seven days, and token cleanup after 24 hours are application defaults to implement with their services. Audit retention needs a controlled archival or purge procedure that preserves the append-only application contract. The schema seeds no environment-specific data.
- Citizen website sessions store only session hashes. Time-based validity, one-time token exchange, Auth/Telegram handlers, report transactions and private media operations belong to their application work. Transactional notification enqueue comes with the D3–D4 job table. The Q&A pointer and pgvector belong to retrieval.

## Subsequent revisions and rollout

Run `uv run --group migrations alembic -c ../supabase/alembic.ini revision -m "describe change"` from `backend/`. Follow SRS §9.5: review both directions, expand before backfill, and enforce constraints after verification. Record the acting deployer and revision in the application audit history for every applied migration. Before a separately approved rollout, review database roles and default grants, private Storage policies, and a recovery path on an equivalent staging environment.

## Durable processing revision

`0002` extends the initial linear history. It adds transactionally queued Telegram
notifications, delivery attempts, leased image jobs, per-image analyses,
intake claim leases, and private upload tracking. Preview from the baseline with
`-x deployer=local-review upgrade 0001:0002 --sql`. For the D3–D4 round
trip, upgrade to `0002`, downgrade to `0001`, then reapply `0002`.
The downgrade refuses to discard live processing records. Revision `0002`
records the operator, database role and direction on both upgrade and downgrade. See the [backend guide](../backend/README.md) for
the PostgreSQL 17 integration tests and operational queries.

## Report analysis revision

Revision `0003` extends the existing job queue with report-level orchestration
and creates municipality-scoped analysis versions, agent runs, suggestions and
append-only decisions. Rehearse upgrade from `0002`, downgrade to `0002`, and
re-upgrade on disposable PostgreSQL 17. The downgrade refuses populated
analysis state. Existing VLM jobs keep their attachment requirement. Analysis
enablement is per municipality through `app_config` and additionally gated by
server configuration. See the [staff setup guide](../backend/README.md#d5d6-staff-review-and-report-analysis).

## Runtime access revision

Revision `0004` adds passwordless API and worker group roles and RLS access for
the queries used by each process. Login roles and passwords are provisioned
separately. Local rehearsal covers rollback and re-upgrade. Rolling it back
removes group membership and interrupts production access. Follow the
[pilot runbook](../docs/PRODUCTION_PILOT.md) for the approved release sequence.

Revision `0005` permits the API role to read the attachment join key and
description from `image_analyses` after FastAPI authorizes the owning report.
The worker retains its existing grants. The revision can be reversed without
changing stored image analyses. Rehearse both directions and verify the compatible
web release before applying the migration to Production.

Revision `0006` adds information-request deadlines, scoped staff write privileges
and durable report-status notifications. The workflow flag stays off until the
database and Mac worker are both compatible. Its downgrade refuses databases with
recorded workflow data. See the [pilot runbook](../docs/PRODUCTION_PILOT.md) for the
separate activation and rollback sequence.
