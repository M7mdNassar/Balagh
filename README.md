# Balagh

Balagh helps one Palestinian municipality receive reports in Arabic through Telegram and manage them through a staff web application. This checkout contains the runnable project foundation. The API exposes a liveness check, the separate worker waits for shutdown, and the web application displays the project name.

## Run locally

Use Python 3.12 with uv and Node 24 with npm. Run each block from the repository root in a separate terminal.

```sh
cd backend
uv sync --locked
uv run --locked uvicorn balagh.main:app --host 127.0.0.1 --no-access-log
```

```sh
curl --fail http://127.0.0.1:8000/api/v1/health
```

Expect HTTP 200 and `{"status":"ok"}`.

```sh
cd backend
WORKER_MODE=1 uv run --locked python -m balagh.worker
```

```sh
cd frontend
npm ci
npm run dev -- --host 127.0.0.1
```

Open the loopback address printed by Vite. Use Ctrl-C to stop either server or the worker. These commands run without credentials or a database.

## Local configuration

The root `.env.example` inventories configuration by owner. To configure a backend setting, copy it to an ignored root `.env` and fill only the required entries privately. From `backend/`, the API and worker read that file. Process environment overrides file settings. Blank values use application defaults. The scaffold validates `WORKER_MODE`, the optional `APP_BASE_URL` and the positive token TTL (default 180 seconds). Integration keys are reserved until their features exist.

For the web app the only permitted public setting is `VITE_API_BASE_URL`. Supply it through the frontend process environment or an ignored `frontend/.env.local`. Vite's environment directory is `frontend/`. Keep the database connection, service-role key, Telegram credentials, session secret and provider keys in the backend environment. Never paste secrets in issues or commit local environment files.

## Contributor references

- [Backend tests and checks](backend/README.md) and [frontend checks](frontend/README.md)
- [Supabase and Alembic](supabase/README.md)
- [Agent operating guide](AGENTS.md) and [development workflow](docs/DEVELOPMENT_WORKFLOW.md)
- [Pilot context and private SRS reference](docs/PROJECT_CONTEXT.md), [architecture](docs/ARCHITECTURE.md) and [decisions](docs/DECISIONS.md)
- [Ten-day roadmap](docs/IMPLEMENTATION_ROADMAP.md) and [current progress](docs/PROGRESS.md)
