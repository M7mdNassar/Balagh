"""Inspect the intended Supabase pilot using a verified read-only transaction."""

import argparse
import json
import os
import re

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row


def target_dsn(url: str, project_ref: str) -> str:
    dsn = url.replace("postgresql+psycopg://", "postgresql://", 1)
    info = conninfo_to_dict(dsn)
    if not (
        re.fullmatch(r"[a-z]{20}", project_ref)
        and re.fullmatch(r"[a-z0-9-]+\.pooler\.supabase\.com", str(info.get("host", "")))
        and str(info.get("user", "")).endswith(f".{project_ref}")
        and info.get("port") == "5432"
        and info.get("dbname") == "postgres"
        and info.get("sslmode") == "verify-full"
        and info.get("sslrootcert")
    ):
        raise ValueError("The DSN must match the target Session Pooler and verify TLS.")
    return dsn


def inspect(dsn: str) -> dict[str, object]:
    with psycopg.connect(dsn, row_factory=dict_row, connect_timeout=5, autocommit=True) as conn:
        conn.execute("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
        try:
            readonly = conn.execute("SHOW transaction_read_only").fetchone()
            if readonly != {"transaction_read_only": "on"}:
                raise ValueError("The inspection transaction must be read-only.")
            conn.execute("SET LOCAL statement_timeout = 5000")
            capabilities = conn.execute(
                """
                SELECT current_setting('server_version') AS server_version,
                  has_schema_privilege(current_user,'public','CREATE') AS can_create_public,
                  rolcreaterole AS can_create_roles,
                  (SELECT ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()) AS server_tls
                FROM pg_roles WHERE rolname=current_user
                """
            ).fetchone()
            objects = conn.execute(
                """
                SELECT c.relname AS relation, c.relkind AS kind, c.relrowsecurity AS rls
                FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname='public' AND c.relkind IN ('r','p','v','m','S','f')
                ORDER BY c.relname
                """
            ).fetchall()
            revisions = (
                conn.execute("SELECT version_num FROM public.alembic_version").fetchall()
                if any(row["relation"] == "alembic_version" for row in objects)
                else []
            )
            roles = conn.execute(
                """
                SELECT rolname, rolcanlogin, rolbypassrls
                FROM pg_roles WHERE rolname IN
                    ('balagh_api', 'balagh_worker', 'balagh_api_login', 'balagh_worker_login')
                ORDER BY rolname
                """
            ).fetchall()
            bucket = conn.execute(
                """
                SELECT public, file_size_limit, allowed_mime_types
                FROM storage.buckets WHERE id='balagh-private-media'
                """
            ).fetchone()
            return {
                "read_only": True,
                "capabilities": capabilities,
                "public_relations": objects,
                "alembic_revisions": revisions,
                "runtime_roles": roles,
                "pilot_bucket": bucket,
            }
        finally:
            conn.execute("ROLLBACK")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-ref", required=True)
    args = parser.parse_args()
    try:
        print(
            json.dumps(inspect(target_dsn(os.environ["DATABASE_URL"], args.project_ref)), indent=2)
        )
    except (psycopg.Error, ValueError, KeyError):
        parser.exit(1, "Preflight failed. Check the explicit Session Pooler DSN, TLS and access.\n")


if __name__ == "__main__":
    main()
