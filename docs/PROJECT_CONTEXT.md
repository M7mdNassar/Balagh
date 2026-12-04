# Project context

Balagh gives citizens one Arabic-first Telegram entry point for municipal problems and gives municipal staff an accountable workflow from intake through resolution. The pilot covers one municipality in Palestine and four categories: roads, water, waste, and street lighting. The future data model carries municipality scope.

Citizens submit text or a confirmed/edited Arabic voice transcript, up to three photos, and a map pin or written location. An unresolved location after one clarification can be saved as `NEEDS_INFORMATION`. A temporary single-use bot link opens personal web tracking. Citizen updates arrive in Telegram. A separate **Ask the Municipality** conversation answers public questions with official sources and preserves any active draft.

Employees act on permitted work, department heads manage assignment and verification, and administrators configure and oversee the pilot. Staff notifications appear in the dashboard. AI suggests triage, priority, location, and duplicate candidates. Staff review suggestions and confirm links. Knowledge retrieval cites authorized material. Analytics uses permitted read-only tools. Training models, automatically merging reports, and multi-municipality rollout fall outside the pilot.

## Specification reference

The implementation reference is *Balagh — Software Requirements Specification and Technical Design*, v3.5, final submission review, 4 December 2026. Obtain the PDF privately and place it at `docs/reference/Balagh_SRS_v3.5.pdf`. From the repository root verify it with:

```sh
shasum -a 256 docs/reference/Balagh_SRS_v3.5.pdf
```

Expected SHA-256: `f4ec162ca735cd0df366ab40875e50893c5ae585ab48be73f44abe2318a526ea`. The exact path is ignored in Git at the owner's request. A fresh checkout needs a separately supplied copy. Public distribution is pending owner approval.

Use §§3–6 for permissions, intake and workflow, §§7–12 for design and contracts, and §§13–16 for quality, hosting, verification and milestones.
