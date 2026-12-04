# Progress

**4 December 2026 · Foundation setup** — Local branch `chore/project-foundation` is based on `main` at `2a1ff54`. The API, idle worker, frontend placeholder, Alembic layout, environment example, contributor guides and CI configuration are present. Latest completed work is the local scaffold. SRS M1 still requires staging Telegram intake.

| Local verification | Observed result |
| --- | --- |
| Locked Python install, Ruff formatting/lint, mypy, pytest | Passed. Three tests cover health, invalid TTL and worker lifecycle. |
| Live processes | API returned HTTP 200 and the exact health JSON. Idle worker logged startup and shutdown and exited 0 on SIGTERM. |
| Node 24, npm clean install, lint, type check, production build | Passed. Vite served the app on loopback and Chrome rendered its Arabic/English heading. |
| Configuration boundaries | Blank environment template verified. Git ignores the local PDF, environment files, private key examples and build artifacts. Vite's resolved config allows the public API setting and excludes an unrelated test variable. |
| Supabase and Alembic | Local TOML parsed. Alembic heads/history empty. Revision generation and offline SQL rendering passed in a temporary copy. The Supabase CLI was absent; local database and Storage services were not exercised. |

**GitHub.** Public repository `M7mdNassar/Balagh`, default branch `main`. Repository CLI authentication verified. No foundation-titled issue was found during inspection. The [issue and PR material](DEVELOPMENT_WORKFLOW.md) is prepared locally. Issue and Project card have not been published, board listing lacks `read:project`, and hosted CI requires a subsequent authorized push or PR.

**Next phase.** D1–D2 database baseline. Dependency: owner-authorized inspection of the existing Supabase schema and PostgreSQL version to distinguish fresh setup from v2.1 upgrade. Later dependencies include Telegram/staging access, AI provider credentials, municipally approved documents with visibility labels, and mentor sign-off. The [decision index](DECISIONS.md) tracks draft clarification, AI enqueue recovery and PDF distribution.
