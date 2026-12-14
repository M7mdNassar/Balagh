"""Start the supervised Mac worker with only its named Production credentials."""

import argparse
import fcntl
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

from balagh.pilot_preflight import target_dsn
from dotenv import dotenv_values
from psycopg import Error as DatabaseError
from psycopg.conninfo import conninfo_to_dict


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", required=True)
    parser.add_argument("--project-ref", required=True)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--enable-workflow", action="store_true")
    parser.add_argument("--enable-auto-close", action="store_true")
    args = parser.parse_args()
    if args.enable_auto_close and not args.enable_workflow:
        parser.error("--enable-auto-close requires --enable-workflow")
    root = Path(__file__).resolve().parents[2]
    private = Path.home() / ".local/share/balagh"
    runtime_file = private / "production-runtime.env"
    try:
        if runtime_file.stat().st_mode & 0o077:
            raise ValueError
        runtime = dotenv_values(runtime_file, interpolate=False)
        local = dotenv_values(root / ".env", interpolate=False)
        dsn = target_dsn(
            runtime.get("BALAGH_WORKER_DATABASE_URL") or "", args.project_ref
        )
        info = conninfo_to_dict(dsn)
        project = urlsplit(local.get("SUPABASE_URL") or "")
        origin = urlsplit(args.origin)
        if (
            info.get("user") != f"balagh_worker_login.{args.project_ref}"
            or not Path(info["sslrootcert"]).is_file()
            or project.netloc != f"{args.project_ref}.supabase.co"
            or project.scheme != "https"
            or origin.scheme != "https"
            or origin.hostname is None
            or args.origin.rstrip("/") != f"https://{origin.hostname}"
        ):
            raise ValueError
        storage_key = runtime.get("BALAGH_WORKER_STORAGE_KEY") or local.get(
            "SUPABASE_SERVICE_ROLE_KEY"
        )
        token = local.get("TELEGRAM_BOT_TOKEN")
        if not storage_key or not token:
            raise ValueError
    except (OSError, ValueError, KeyError, DatabaseError):
        parser.exit(
            1,
            "Worker configuration failed. Check the private files, target and TLS CA.\n",
        )

    if args.check:
        print("Worker configuration verified locally.")
        return
    os.umask(0o077)
    lock = (private / "worker.lock").open("a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        parser.exit(1, "The local Balagh worker is already running.\n")
    os.set_inheritable(lock.fileno(), True)
    environment = {
        key: value
        for key, value in os.environ.items()
        if key in {"HOME", "LANG", "PATH", "TMPDIR"}
    }
    environment.update(
        PROCESSING_DATABASE_URL=dsn,
        APP_BASE_URL=args.origin,
        SUPABASE_URL=project.geturl(),
        SUPABASE_SECRET_KEY=storage_key,
        TELEGRAM_BOT_TOKEN=token,
        PRIVATE_MEDIA_BUCKET="balagh-private-media",
        DURABLE_PROCESSING_ENABLED="true",
        REPORT_ANALYSIS_ENABLED="false",
        REPORT_WORKFLOW_ENABLED="true" if args.enable_workflow else "false",
        REPORT_AUTO_CLOSE_ENABLED="true" if args.enable_auto_close else "false",
        USE_FIXTURE_ADAPTERS="false",
        WORKER_LOG_FILE=str(private / "worker.jsonl"),
    )
    for name in (
        "REPORT_ANALYSIS_FROM",
        "GROQ_API_KEY",
        "GROQ_VISION_ENABLED",
        "REPORT_ANALYSIS_ENABLED",
        "CITIZEN_LIFECYCLE_ENABLED",
        "CITIZEN_RAG_ENABLED",
        "EMPLOYEE_RAG_ENABLED",
        "BALAGH_EMBEDDING_MODEL_DIR",
    ):
        if runtime.get(name):
            environment[name] = runtime[name]
    os.chdir(root / "backend")
    os.execve(
        sys.executable, [sys.executable, "-B", "-m", "balagh.worker"], environment
    )


if __name__ == "__main__":
    main()
