# Local Supabase and Alembic

Supabase provides PostgreSQL, pgvector and private Storage for the pilot. The local configuration selects PostgreSQL 17 as a development default. Check the existing project's major version during the approved database baseline phase. The CLI's SQL migration and seed runners are disabled. FastAPI owns application authentication.

Alembic owns the entire application migration history under `migrations/versions/`. A fresh clone can inspect the history without the Supabase CLI, Docker, credentials, or a database. From `backend/` run:

```sh
uv sync --locked --group migrations
uv run --locked --group migrations alembic -c ../supabase/alembic.ini heads
uv run --locked --group migrations alembic -c ../supabase/alembic.ini history
```

An empty result is expected for the scaffold. The following workflow is for the database phase. First obtain owner approval for inspecting the existing project, determine fresh versus v2.1 baseline, and compare its version to local configuration. For a disposable local Supabase stack use the Supabase CLI and a running container runtime, then run `supabase start` from the repository root in a private terminal. Keep its generated credentials private. Set `DATABASE_URL` in the ignored root `.env` to the intended **local** PostgreSQL connection using the SQLAlchemy `postgresql+psycopg` driver. The Supabase HTTPS URL and service-role key serve different purposes.

From `backend/`, create a revision with `uv run --group migrations alembic -c ../supabase/alembic.ini revision -m "describe change"`. Write upgrade and downgrade operations, inspect indexes and data retention, and have the migration reviewed. Preview SQL offline with `upgrade head --sql` on that same Alembic command. On a disposable local database verify `upgrade head`, `downgrade -1` and re-upgrade. Review rollback implications for data before any downgrade.

SRS §9.5 calls for ordered, reversible expand/contract migrations. Add structures first, backfill separately, and enforce constraints after verification. Plan the deployer audit trail when the baseline introduces auditing. Remote inspection, linking or application requires a separately authorized database phase.
