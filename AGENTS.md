# Working on Balagh

At the start of each task, read this file, then [project context](docs/PROJECT_CONTEXT.md), [architecture](docs/ARCHITECTURE.md), [decisions](docs/DECISIONS.md), and [progress](docs/PROGRESS.md), in that order. Read the relevant sections of the private SRS v3.5 before feature implementation. Its expected path and checksum are in project context. A contributor missing the PDF obtains an approved copy privately.

Use the SRS for product and technical requirements, the owner's instructions for authorized scope, and accepted ADRs and existing code for implementation history. If they conflict, identify the exact requirement and impact, propose the smallest consistent solution, and record consequential decisions with their status. Bring unresolved product or security choices to the owner.

## Understand → Plan → Implement → Verify → Document → Report

1. **Understand.** Inspect status, branch, affected code, tests, and dependencies. Preserve uncommitted work. Identify applicable SRS sections and existing patterns.
2. **Plan.** Use the [issue and branch workflow](docs/DEVELOPMENT_WORKFLOW.md). State scope, likely files, risks, dependencies, acceptance checks, and intended changes before coding.
3. **Implement.** Make small changes for that issue. Reuse working code. Keep unrelated code intact and dependencies minimal. Put domain logic behind application services. Add or update tests for changed behavior.
4. **Verify.** Run the relevant tests, lint, types, and builds. Exercise the normal entry point. Inspect the final diff for unrelated edits, broken imports, leaked secrets and private material. Report any check that could not run and the concrete reason.
5. **Document.** Update progress after each completed task and the affected architecture, workflow, roadmap, or ADR. Record the latest demonstrated milestone and remaining work.
6. **Report.** Give the issue link, Project card state, branch, commits, checks and results, remaining decisions, and next task. Prepare PR text covering scope, SRS references, verification, and known limits. Pushes, PR publication, merges, deployments and remote database operations require explicit owner authorization.

## Project boundaries

- Build one FastAPI modular monolith and one separate worker in the same package. Use PostgreSQL for durable jobs. Process memory cannot guarantee delivery.
- Derive trusted citizen identity inside the validated Telegram path. Keep staff and citizen authorization in FastAPI. Keep secrets, private media, internal documents and operational data server-side.
- A human owns municipal decisions. Preserve report commits through provider outages. Bound provider access through adapters and agent inputs through the applicable permissions.
- Keep the privately supplied PDF at its ignored reference path. Record credentials only through private environment configuration. Never reset the pilot database, force-push, or discard another contributor's work.
