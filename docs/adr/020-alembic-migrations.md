# ADR-020 — Alembic owns application migrations

**Status** Accepted for the foundation. **Source** SRS §9.5 and the agreed repository layout.

**Context.** Supabase local tooling conventionally applies SQL revisions from its migrations directory. The SRS requires ordered, reversible Alembic revisions, review and expand/contract changes. Two independent revision histories make it unclear which changes have been applied.

**Decision.** Store one Alembic environment at `supabase/migrations/`, with revision scripts in `versions/`. Keep the CLI's SQL migration and seed runners disabled in local configuration. Run Alembic through the backend's locked migration dependency group.

**Consequences.** Teams can inspect and generate revision history offline. Upgrades and downgrades target an explicitly configured PostgreSQL connection. The first business revision depends on inspection of the existing schema during the authorized database phase.
