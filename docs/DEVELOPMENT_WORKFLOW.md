# Development workflow

Use an issue per task. Include the problem, relevant SRS sections/FRs, scope, dependencies, acceptance criteria and tests. Add it to the existing Project and choose the matching status after inspecting the board's fields. The owner account's repository authentication was verified for this scaffold; the Project listing required the missing `read:project` scope. Write operations require Project write access.

Branch from the confirmed base, normally `main`, using `feature/<issue>-<description>`, `fix/<issue>-<description>`, or `chore/<issue>-<description>`. The foundation uses the agreed exception `chore/project-foundation`. Check for existing branches and local edits first. Commit reviewable units with Conventional Commits such as `chore(backend): establish API and worker entry points`.

Before requesting review, run relevant locked checks from the component READMEs, inspect changes for private material, and update project memory. Prepare PR text with issue link, behavior, SRS sections, tests, and remaining limitations. Obtain explicit authorization before pushing or publishing the PR. Milestone reviews use the [roadmap gates](IMPLEMENTATION_ROADMAP.md); report what was actually exercised.

## Foundation issue and board handoff

**Title** — Establish the Balagh repository and local development foundation

**Issue body** — Copy the following Markdown to a local file when publishing the issue.

```markdown
## Context
Establish the contributor workflow and runnable local scaffold for the single-municipality pilot. References: SRS v3.5 §§7, 9.5, 10.1, 12, 14.2, 15 and 16.

## Scope
Set up the FastAPI API and idle worker, React/Vite/Tailwind placeholder, local Supabase configuration, Alembic layout, locked checks, contributor documentation and private SRS reference.

## Acceptance and tests
- API starts without credentials and GET /api/v1/health returns 200 with {"status":"ok"}.
- Worker starts idle and exits cleanly on termination. Frontend starts, renders Balagh and builds.
- Backend formatting, lint, types and tests pass. Frontend lint, types and build pass.
- Alembic history is empty and readable offline. The PDF and secrets are ignored.
- Document the ten-working-day roadmap, security boundaries, decisions and actual access limits.

## Dependencies
Python 3.12, uv, Node 24, npm, and a privately supplied SRS. Project editing requires board access. Remote schema work and feature implementation belong to later issues.
```

On authorization, save that body to a private temporary file and set `ISSUE_BODY_FILE` to its path. Check existing issues first. These commands use the resulting issue URL and the actual Project number returned by the owner listing:

```sh
gh issue list --repo M7mdNassar/Balagh --state all --search 'foundation in:title'
gh issue create --repo M7mdNassar/Balagh --title 'Establish the Balagh repository and local development foundation' --body-file "$ISSUE_BODY_FILE"
gh project list --owner M7mdNassar
gh project field-list "$PROJECT_NUMBER" --owner M7mdNassar
gh project item-add "$PROJECT_NUMBER" --owner M7mdNassar --url "$ISSUE_URL"
```

Use the existing Balagh board. Set its status to the board's review-ready equivalent after verification if available. `gh project item-edit --id "$ITEM_ID" --project-id "$PROJECT_ID" --field-id "$STATUS_FIELD_ID" --single-select-option-id "$OPTION_ID"` takes IDs from the board's item and field listings. Record the actual URL and status in progress. For authorized write access the account owner can use `gh auth refresh -s project`.

**Prepared PR summary** — Establish the Balagh API, idle worker and web placeholder, version-controlled checks, Alembic layout and contributor guides. Review the configuration boundaries and follow the component READMEs to reproduce the checks. The current verification record and outstanding dependencies are in [progress](PROGRESS.md).
