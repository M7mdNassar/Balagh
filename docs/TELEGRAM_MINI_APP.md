# Balagh inside Telegram

This is a local release candidate for [#55](https://github.com/M7mdNassar/Balagh/issues/55).
It ships disabled. The screenshots use a simulated Telegram launch and local fixture data.

<img src="mini/home.png" width="246" alt="Arabic home with a new report action"> <img src="mini/review.png" width="246" alt="Arabic pothole report before submission"> <img src="mini/en.png" width="202" alt="English home with a submitted report">

## Owner checklist

1. Confirm the Telegram session extension and temporary answer visibility in
   [Decisions](DECISIONS.md#telegram-mini-app--local-candidate). Keep the existing bot.
2. Authorize release of the API, frontend, worker and migration through the
   [pilot runbook](PRODUCTION_PILOT.md). Apply Alembic revision `0023` with an
   authorized migration login before enabling the flag. Leave credentials in
   the existing private deployment settings. No new provider or bot token is required.
3. Build the Docker image. It includes both frontend entries. For a separate local build
   run `npm ci` and `npm run build` in frontend, then set the API's `WEB_DIST_DIR`
   to the absolute path of the resulting dist directory. Serve the app and
   API from the same public HTTPS origin. Configure `APP_BASE_URL` to that
   origin without a path and include the exact origin in `ALLOWED_ORIGINS`.
4. On the pilot API and worker enable `DURABLE_PROCESSING_ENABLED`,
   `CITIZEN_LIFECYCLE_ENABLED` and `MINI_APP_ENABLED`. Enable
   `REPORT_WORKFLOW_ENABLED` for information requests. Voice requires working
   `GROQ_ASR_ENABLED` and an API-side key. Municipality questions require
   `CITIZEN_RAG_ENABLED`, approved public sources and a configured worker.
   Verify readiness, private storage and worker heartbeat. Test in a limited
   pilot first. The existing Telegram allowlist affects chat as well as the app.
5. In the official [BotFather](https://t.me/BotFather) conversation use
   `/mybots` → your bot → Bot Settings → Configure Mini App → Enable Mini App.
   Set the URL to `https://YOUR-HOST/mini`. Use `/setmenubutton` for the same URL
   and label **فتح بلاغ**. See [Telegram launch options](https://core.telegram.org/bots/webapps).
   Keep the webhook pointing to `/telegram/webhook`.
6. Open the private chat and send `/start` before the first launch. A direct visit in
   an ordinary browser has no Telegram assertion. Reopen from Telegram after
   session expiry or if launch confirmation was lost.

## Pilot checks

- On Android and iOS test both languages, light and dark mode, virtual keyboard,
  back button, microphone denied, location denied and slow connections.
- Start a report, type a description, leave and resume. Confirm a voice transcript,
  remove and replace a photo, check a pin and try a vague address. A draft expires
  after 30 minutes of inactivity. Only acknowledged edits survive process loss.
- Try the fallback commands `/report`, `/track`, `/ask` and `/help`.
  Finish or discard a draft before replying to a municipality information request.
  A follow-up photo attaches immediately. Send text or a location to complete the reply.
- Confirm a test report twice following a simulated lost response. Check one report
  and one reference. Verify chat delivery after worker restart. Check public history,
  information requests, evaluation and reopening when eligible.
- Ask a service question and verify public references. Telegram receives the
  answer independently of whether the Mini App stays open. The app has no permanent
  conversation history. Do not enter personal details in questions.
- Confirm another account cannot open the first citizen's report or attachments.
  Test notification links and permission changes with pilot accounts.

## Performance and rollback

Run `npm run build`, `npm run lint`, then `node --test tests/*.mjs` in frontend.
The build test budgets 180 kB gzipped for first-party launch JavaScript, including
preloads. Measure real launch p75 and API p95 separately on pilot devices using
request IDs and Server-Timing. Do not capture launch assertions, addresses,
question text, tokens or private media in diagnostics.

Warm pilot targets are 2 s interactive launch at p75, 800 ms for home, 700 ms for
a draft save and 1.5 s for detail and submission at p95 excluding media uploads.
Record cold boots separately. [Render's free tier](https://render.com/docs/free#spinning-down-on-idle)
can sleep after 15 minutes without traffic. The current Mac worker must be running
for notifications and AI jobs. Always-on infrastructure needs a separate cost decision.

To roll back the UI, restore the previous BotFather menu and disable the Mini App
on the worker and API. Keep the additive database revision. Existing chat and
tracking remain available. Previously sent Mini App buttons will no longer open.
The migration refuses downgrade when Mini App question records or active draft
edits would be lost.
