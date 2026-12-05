"""Run with BALAGH_PG17_BIN pointing to a PostgreSQL 17 binaries directory."""

import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, cast
from urllib.parse import quote
from uuid import UUID, uuid4

import pytest

psycopg = pytest.importorskip("psycopg")

ALEMBIC_CONFIG = Path(__file__).resolve().parents[2] / "supabase" / "alembic.ini"


@pytest.fixture
def postgres(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, str]]:
    binaries = os.environ.get("BALAGH_PG17_BIN")
    if not binaries:
        pytest.skip("Set BALAGH_PG17_BIN to run the disposable PostgreSQL 17 tests")
    bin_path = Path(binaries).resolve()
    assert subprocess.check_output([bin_path / "postgres", "--version"], text=True).startswith(
        "postgres (PostgreSQL) 17."
    )
    root = tmp_path_factory.mktemp("baseline")
    data = root / "data"
    with TemporaryDirectory(prefix="balagh-pg-", dir="/tmp") as socket_dir:
        with pytest.MonkeyPatch.context() as env:
            for key in tuple(os.environ):
                if key.startswith("PG"):
                    env.delenv(key)
            start_cluster(bin_path, data, root, socket_dir)
            try:
                yield {"host": socket_dir, "dbname": "postgres", "user": "balagh_test"}
            finally:
                subprocess.run(
                    [bin_path / "pg_ctl", "-D", data, "-w", "-m", "fast", "stop"],
                    check=True,
                    capture_output=True,
                )


def start_cluster(bin_path: Path, data: Path, root: Path, socket_dir: str) -> None:
    result = subprocess.run(
        [
            bin_path / "initdb",
            "-D",
            data,
            "-A",
            "trust",
            "-U",
            "balagh_test",
            "--no-locale",
            "--encoding=UTF8",
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    with (data / "postgresql.conf").open("a") as config:
        config.write(f"\nlisten_addresses = ''\nunix_socket_directories = '{socket_dir}'\n")
    log = root / "postgres.log"
    result = subprocess.run(
        [bin_path / "pg_ctl", "-D", data, "-l", log, "-w", "start"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, log.read_text() if log.exists() else result.stderr


def migrate(
    postgres: dict[str, str], *command: str, deployer: str = "Operator O'Neil"
) -> subprocess.CompletedProcess[str]:
    url = f"postgresql+psycopg://balagh_test@/postgres?host={quote(postgres['host'], safe='')}"
    cli = Path(sys.executable).with_name("alembic")
    return subprocess.run(
        [cli, "-c", ALEMBIC_CONFIG, "-x", f"deployer={deployer}", *command],
        env={**os.environ, "DATABASE_URL": url},
        check=False,
        capture_output=True,
        text=True,
    )


def run_migration(postgres: dict[str, str], *command: str) -> str:
    result = migrate(postgres, *command)
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_migration_lifecycle(postgres: dict[str, str]) -> None:
    with psycopg.connect(**postgres, autocommit=True) as connection:
        connection.execute("CREATE ROLE anon")
        connection.execute("CREATE ROLE authenticated")
        connection.execute(
            "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO anon, authenticated"
        )

    missing_actor = migrate(postgres, "upgrade", "head", deployer="")
    assert missing_actor.returncode != 0 and "Pass -x deployer=" in missing_actor.stderr
    with psycopg.connect(**postgres) as connection:
        assert connection.execute("SELECT to_regclass('public.reports')").fetchone() == (None,)

    sql = run_migration(postgres, "upgrade", "head", "--sql")
    assert "INSERT INTO public.audit_logs" in sql
    assert "Operator O''Neil" in sql
    assert "CREATE EXTENSION" not in sql

    run_migration(postgres, "upgrade", "head")
    with psycopg.connect(**postgres, autocommit=True) as connection:
        assert connection.execute("SELECT version_num FROM public.alembic_version").fetchall() == [
            ("0001",)
        ]
        assert connection.execute(
            "SELECT metadata FROM public.audit_logs WHERE action = 'MIGRATION_APPLIED'"
        ).fetchall() == [
            ({"revision": "0001", "deployer": "Operator O'Neil", "database_role": "balagh_test"},)
        ]
        assert connection.execute("""
            SELECT count(*) FROM pg_tables WHERE schemaname = 'public' AND NOT rowsecurity
        """).fetchone() == (0,)
        assert connection.execute("""
            SELECT count(*) FROM information_schema.role_table_grants
            WHERE table_schema = 'public' AND grantee IN ('anon', 'authenticated')
        """).fetchone() == (0,)

    run_migration(postgres, "downgrade", "base")
    with psycopg.connect(**postgres) as connection:
        assert connection.execute("SELECT to_regclass('public.reports')").fetchone() == (None,)
        assert connection.execute(
            "SELECT to_regprocedure('public.balagh_reject_history_mutation()')"
        ).fetchone() == (None,)
    run_migration(postgres, "upgrade", "head")
    with psycopg.connect(**postgres) as connection:
        assert connection.execute("SELECT count(*) FROM public.audit_logs").fetchone() == (1,)
        assert connection.execute("SELECT version_num FROM public.alembic_version").fetchone() == (
            "0001",
        )


def new_id(connection: Any, sql: str, args: tuple[Any, ...]) -> UUID:
    return cast(UUID, connection.execute(sql, args).fetchone()[0])


def test_baseline_integrity_and_downgrade_guard(postgres: dict[str, str]) -> None:
    run_migration(postgres, "upgrade", "head")
    with psycopg.connect(**postgres, autocommit=True) as connection:
        municipal_sql = "INSERT INTO municipalities (name, code) VALUES ('Test', %s) RETURNING id"
        first = new_id(connection, municipal_sql, ("first",))
        second = new_id(connection, municipal_sql, ("second",))
        citizen_sql = """
            INSERT INTO citizen_accounts (municipality_id,telegram_user_id) VALUES (%s,%s)
            RETURNING id
        """
        citizen = new_id(connection, citizen_sql, (first, 42))
        other_citizen = new_id(connection, citizen_sql, (first, 43))
        with pytest.raises(psycopg.errors.UniqueViolation):
            connection.execute(citizen_sql, (second, 42))

        category_sql = """
            INSERT INTO issue_categories
                (municipality_id,name,slug,review_target_hours,resolution_target_hours)
            VALUES (%s,'Roads','roads',24,48) RETURNING id
        """
        category = new_id(connection, category_sql, (first,))
        other_category = new_id(connection, category_sql, (second,))

        report_sql = """
            INSERT INTO reports
                (municipality_id,citizen_id,category_id,reference,description,
                 input_method,status,client_nonce)
            VALUES (%s,%s,%s,%s,'Pothole','TEXT','NEEDS_INFORMATION',%s) RETURNING id
        """
        nonce = uuid4()
        report = new_id(connection, report_sql, (first, citizen, category, "BLG-1", nonce))
        with pytest.raises(psycopg.errors.UniqueViolation):
            connection.execute(report_sql, (first, citizen, category, "BLG-2", nonce))
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            connection.execute(report_sql, (first, citizen, other_category, "BLG-3", uuid4()))
        with pytest.raises(psycopg.errors.CheckViolation):
            connection.execute("UPDATE reports SET status = 'CLOSED' WHERE id = %s", (report,))

        draft_sql = """
            INSERT INTO report_drafts (municipality_id,citizen_id,expires_at)
            VALUES (%s,%s,now() + interval '30 minutes') RETURNING id
        """
        draft = new_id(connection, draft_sql, (first, citizen))
        with pytest.raises(psycopg.errors.UniqueViolation):
            connection.execute(draft_sql, (first, citizen))
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            connection.execute(
                "INSERT INTO telegram_conversations (municipality_id,citizen_id,active_draft_id)"
                " VALUES (%s,%s,%s)",
                (first, other_citizen, draft),
            )
        with pytest.raises(psycopg.errors.CheckViolation):
            connection.execute(
                """
                INSERT INTO draft_attachments
                    (municipality_id,draft_id,storage_path,media_type,mime_type,file_size,display_order)
                VALUES (%s,%s,'test/fourth.jpg','IMAGE','image/jpeg',100,4)
            """,
                (first, draft),
            )
        connection.execute("UPDATE report_drafts SET ended_at = now() WHERE id = %s", (draft,))
        assert new_id(connection, draft_sql, (first, citizen)) != draft

        connection.execute(
            """
            INSERT INTO report_status_history
                (municipality_id,report_id,new_status,actor_type)
            VALUES (%s,%s,'NEEDS_INFORMATION','SYSTEM')
        """,
            (first, report),
        )
        for statement in (
            "UPDATE report_status_history SET citizen_visible = true",
            "DELETE FROM audit_logs",
            "TRUNCATE report_assignments",
        ):
            with pytest.raises(psycopg.errors.ObjectNotInPrerequisiteState):
                connection.execute(statement)
    refused = migrate(postgres, "downgrade", "base")
    assert refused.returncode != 0
    assert "Refusing to remove a populated Balagh baseline" in refused.stderr
    with psycopg.connect(**postgres) as connection:
        assert connection.execute("SELECT count(*) FROM public.reports").fetchone() == (1,)
        assert connection.execute("SELECT version_num FROM public.alembic_version").fetchone() == (
            "0001",
        )
