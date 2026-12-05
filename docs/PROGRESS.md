# Progress

**D3–D4 · Durable processing and multimodal intake** — Local implementation and
verification and final review are complete on `feature/5-durable-processing`. [Issue #5](https://github.com/M7mdNassar/Balagh/issues/5)
is **In Progress** on the [Balagh Project](https://github.com/users/M7mdNassar/projects/2)
pending publication and review. The D1–D2 database baseline is integrated through
[PR #4](https://github.com/M7mdNassar/Balagh/pull/4).

| Area | Status |
| --- | --- |
| Database | Alembic `0002` is the single head. It adds Telegram update claims, notification jobs and attempts, image jobs and results, private upload tracking, and migration audit attribution. |
| Runtime | Secret-validated Telegram intake persists drafts and confirms reports atomically with reference notifications. The worker recovers leases and reconciles missing post-commit image jobs. Local ASR and VLM fixtures exercise the same provider contracts as the future hosted adapters. |
| Verification | Ruff formatting and lint, mypy, and all 15 tests passed after final review with disposable PostgreSQL 17.12. Added coverage for concurrent photos, onboarding, invalid input, uncertain locations, report-owner notification integrity and downgrade attribution. The [CI follow-up](https://github.com/M7mdNassar/Balagh/issues/7) provisions PG17 and makes those integration tests mandatory in GitHub Actions. |
| Staging gate | Live Telegram and Storage, approved hosted providers, and staging migration and deployment require separate approval. M1 staging submission and the remaining staff-side work are still pending. |

See the [backend guide](../backend/README.md) for test commands, the retry
operator command, and staging checks. The [decision record](DECISIONS.md)
documents reconciliation, delivery guarantees and provider gates. D5–D6 remains
a separate milestone.
