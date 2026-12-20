# Contributing to Balagh

Team workflow for one change from issue to review. Start with the [Balagh board](https://github.com/users/M7mdNassar/projects/2) and the [open issues](https://github.com/M7mdNassar/Balagh/issues).

## Start a branch

1. Reuse the matching issue or create one with the problem, scope, acceptance checks and relevant SRS references. Add it to the existing board and move it to **In Progress**.
2. Run `git status -sb` and `git branch -a`. If you have unfinished edits, save them on their own branch first. Check whether a teammate already has a branch for this issue.
3. Start from the latest remote `main` unless the team agreed on a different base. Replace the example with your issue number and a short description.

```sh
git fetch origin
git switch --no-track -c feature/42-report-filters origin/main
```

| Change | Branch example | Commit example |
| --- | --- | --- |
| Feature | `feature/42-report-filters` | `feat(staff): filter reports by category` |
| Bug fix | `fix/43-voice-retry` | `fix(telegram): keep the draft after a failed retry` |
| Docs or maintenance | `chore/44-setup-guide` | `docs: clarify local setup` |

Returning to an existing branch? Use `git switch <branch>` for a local branch or `git switch --track origin/<branch>` for a remote-only branch. To bring in changes from main on a clean task branch, run `git fetch origin` then `git merge origin/main`. Resolve conflicts with the author if needed. Never force-push.

## Run locally

Use **Python 3.12**, **uv**, **Node.js 24** and **npm**. In a fresh checkout with integrations off, start each block in a separate terminal from the repository root.

**API**

```sh
cd backend
uv sync --locked
uv run --locked uvicorn balagh.main:app --host 127.0.0.1 --no-access-log
```

**Website**

```sh
cd frontend
npm ci
npm run dev -- --host 127.0.0.1
```

Open the address Vite prints. The [API health check](http://127.0.0.1:8000/api/v1/health) should return `{"status":"ok"}`. This checks startup only. Staff login, tracking and job processing need local data and configuration.

**Worker** · For background tasks, verify the database and integration settings point to local test resources before starting. With processing disabled, the worker stays idle.

```sh
cd backend
WORKER_MODE=1 uv run --locked python -m balagh.worker
```

Use Ctrl+C to stop each process. See [.env.example](.env.example) for settings. The API and worker read the ignored root `.env`. Only `VITE_API_BASE_URL` belongs in browser configuration. Keep secrets, private documents and real report data out of Git, issues and screenshots.

## Check and commit

Run the checks that cover your change. Add a regression test for a bug. For visible UI changes, check Arabic RTL and English LTR on a phone-sized screen and desktop.

| Area | From the component directory |
| --- | --- |
| [Backend](backend/README.md) | `uv sync --locked --group migrations --group embeddings`, then `uv run --no-sync pytest -q -k test_name` with your actual test name. Run Ruff and mypy as in [CI](.github/workflows/checks.yml). |
| [Frontend](frontend/README.md) | `npm run lint`, `npm run typecheck`, `npm run build` |
| [Database](supabase/README.md) | Use Alembic and disposable PostgreSQL 17 with pgvector. Set `BALAGH_PG17_BIN` to the binaries directory for integration tests. Check for skipped tests. |
| Documentation | Preview Markdown, follow links and check images. |

Update [progress](docs/PROGRESS.md) and any affected design notes. From the repository root, stage only your files and inspect the exact diff. This example updates the setup instructions.

```sh
git status -sb
git add README.md
git diff --cached --check
git diff --cached
git commit -m "docs: clarify local setup"
```

## Request review

With owner approval, publish your task branch and open a pull request against `main`. Confirm the branch name before pushing.

```sh
git branch --show-current
git push -u origin HEAD
```

Use [New pull request](https://github.com/M7mdNassar/Balagh/compare) and select your branch. Include the following in the description.

- **Issue** · `Closes #42` if the PR completes the issue, or `Refs #42` for partial work.
- **Change** · What changed, why, and the relevant SRS sections.
- **Verification** · Checks run, results and any remaining limitations.

Link the PR on the issue and keep the card current. Push follow-up commits to the same branch after approval. Merging, deployment and remote database operations each require explicit owner approval.

[Team workflow](docs/DEVELOPMENT_WORKFLOW.md) · [Project context and private SRS](docs/PROJECT_CONTEXT.md) · [Repository instructions](AGENTS.md)
