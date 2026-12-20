<h1 align="center">Balagh &nbsp;·&nbsp; بلاغ</h1>

<p align="center">
  <strong>Report a municipal problem in Arabic. Follow it from Telegram to resolution.</strong>
</p>

<p align="center">
  <a href="CONTRIBUTING.md#run-locally">Run locally</a> &nbsp;·&nbsp;
  <a href="docs/ARCHITECTURE.md">Architecture</a> &nbsp;·&nbsp;
  <a href="CONTRIBUTING.md">Contribute</a> &nbsp;·&nbsp;
  <a href="LICENSE">MIT License</a>
</p>

Balagh connects residents with municipal teams in Jenin, Palestine. The pilot covers **roads, water, waste and street lighting**. Residents use Telegram and a personal tracking page. Staff work from a shared dashboard in Arabic or English.

## One report, from street to dashboard

> <span dir="rtl">في تسرّب مي عند مدخل السوق الجنوبي.</span>
>
> *There’s a water leak at the south entrance to the market.*

1. **Report.** A resident sends a voice note, corrects the transcript, adds a photo and a location, then confirms. Balagh saves the report and returns a reference.
2. **Review.** Staff check the evidence and see whether another report might describe the same leak. A department head assigns the work.
3. **Follow up.** Staff record the repair and verify the outcome. The resident gets updates in Telegram and can request reopening if the leak returns.

## How it works

[![Telegram and the React website connect to FastAPI on Render. Supabase stores reports, files and jobs. A separate worker processes jobs and sends replies.](docs/balagh-architecture.svg)](docs/balagh-architecture.svg)

FastAPI saves the confirmed report and its background jobs in one PostgreSQL transaction. A separate Python worker picks up those jobs and retries interrupted work. The report stays on file even if an AI provider is unavailable.

| Where AI helps | What people see |
| --- | --- |
| **Intake** | An editable Arabic transcript and image observations for review. |
| **Staff review** | Suggested categories, priorities and possible duplicates. Staff decide what to apply. |
| **Municipal questions** | Answers with citations from approved sources. Internal guidance stays within staff permissions. |
| **Service analytics** | Suggested metrics for a question. Staff confirm the selection and PostgreSQL calculates the figures. |

## Explore the project

[API & worker](backend/README.md) · [Web app](frontend/README.md) · [Database](supabase/README.md) · [Design decisions](docs/DECISIONS.md) · [Pilot runbook](docs/PRODUCTION_PILOT.md)

See [project progress](docs/PROGRESS.md) for what has been verified locally and in the pilot. AI capabilities depend on configuration.
