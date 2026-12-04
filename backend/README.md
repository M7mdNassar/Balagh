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
