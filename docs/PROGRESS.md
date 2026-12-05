# Progress

**5 December 2026 · D1–D2 database baseline** — Foundation [PR #2](https://github.com/M7mdNassar/Balagh/pull/2) is merged. [Issue #3](https://github.com/M7mdNassar/Balagh/issues/3) tracks the baseline on the [Balagh Project](https://github.com/users/M7mdNassar/projects/2). The local work is on `feature/3-database-baseline`.

| Area | Status |
| --- | --- |
| Approved starting state | The read-only inventory found PostgreSQL 17.12 and no Balagh application objects or migration history. |
| Local database baseline | Alembic revision `0001` defines identity and sessions, municipality routing, persisted Telegram intake, reports, private-media metadata, history and audit. It records the operating deployer and revision. |
| Local verification | PostgreSQL 17.12 disposable-cluster tests passed offline rendering, upgrade, downgrade, and re-upgrade. Negative cases covered missing deployer attribution, duplicate identity/nonce, cross-ownership references, draft and media limits, and history and downgrade protection. |
| Deployment | Remote application and private Storage provisioning require separate approval. The local test suite uses native PostgreSQL with representative Supabase browser roles. |
| M1 acceptance | Pending staff authentication and RBAC, Telegram intake and report services, private media, and the staging submission demonstration. |

Endpoints and worker behavior remain at the foundation scaffold. The [migration guide](../supabase/README.md) records local reproduction commands and rollback limits. The [roadmap](IMPLEMENTATION_ROADMAP.md) retains the later milestones.
