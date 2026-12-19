import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from io import BytesIO
from threading import Barrier, Event
from typing import Any
from unittest.mock import Mock
from uuid import UUID

import psycopg
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from psycopg.conninfo import make_conninfo
from test_database_baseline import migrate, run_migration

from balagh.main import app
from balagh.processing.adapters import AdapterError, FixtureASR, FixtureVision, Media, MediaResult
from balagh.processing.database import Database
from balagh.processing.intake import Intake
from balagh.processing.jobs import Consumer, Jobs, Queue
from balagh.processing.maintenance import expire_drafts, purge_old_drafts
from balagh.processing.runtime import Runtime
from balagh.worker import run

WEBHOOK = "/telegram/webhook"
HEADERS = {"X-Telegram-Bot-Api-Secret-Token": "fixture-webhook-secret"}


def fixture_photo() -> bytes:
    buffer = BytesIO()
    with Image.new("RGB", (8, 8)) as image:
        image.save(buffer, format="JPEG")
    return buffer.getvalue()


class LocalAdapters:
    def __init__(self) -> None:
        self.files = {
            "voice": b"OggS" + b"\x00" * 21 + b"OpusHead",
            "image": fixture_photo(),
            "invalid": b"not an image",
        }
        self.objects: dict[str, bytes] = {}
        self.deliveries: list[tuple[int, str]] = []
        self.send_failure = False
        self.callback_acks: list[str] = []

    async def download(self, file_id: str, limit: int) -> bytes:
        value = self.files[file_id]
        assert len(value) <= limit
        return value

    async def typing(self, recipient: int) -> None:
        pass

    async def send(self, recipient: int, text: str, *, question_reply: bool = False) -> int:
        if self.send_failure:
            raise AdapterError("rate_limited", retry_after=600)
        self.deliveries.append((recipient, text))
        return len(self.deliveries)

    async def acknowledge_callback(self, callback_id: str) -> None:
        self.callback_acks.append(callback_id)

    async def put(self, path: str, media: Media) -> None:
        self.objects[path] = media.content

    async def get(self, path: str, limit: int) -> bytes:
        value = self.objects[path]
        assert len(value) <= limit
        return value

    async def delete(self, path: str) -> None:
        self.objects.pop(path, None)


class FailingASR:
    async def transcribe(self, audio: Media) -> MediaResult:
        raise AdapterError("provider_timeout")


class InvalidVision:
    async def describe(self, image: Media) -> MediaResult:
        return MediaResult(text="x" * 1001, provider="fixture", model="invalid")


def seed(postgres: dict[str, str]) -> UUID:
    with psycopg.connect(make_conninfo(**postgres)) as connection:
        municipality = connection.execute(
            "INSERT INTO municipalities(name,code) VALUES ('Fixture','fixture') RETURNING id"
        ).fetchone()
        assert municipality is not None
        tenant = municipality[0]
        connection.execute(
            """
            INSERT INTO issue_categories (municipality_id,name,slug,review_target_hours,
                                          resolution_target_hours)
            VALUES (%s,'الطرق','roads',24,48)
            """,
            (tenant,),
        )
    assert isinstance(tenant, UUID)
    return tenant


@pytest.fixture
def services(
    postgres: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> tuple[Runtime, LocalAdapters]:
    run_migration(postgres, "upgrade", "head")
    db = Database(make_conninfo(**postgres))
    jobs = Jobs(db)
    adapters = LocalAdapters()
    runtime = Runtime(
        Intake(db, jobs, adapters, adapters, FixtureASR(), seed(postgres)),
        Consumer(jobs, adapters, adapters, FixtureVision()),
    )
    monkeypatch.setenv("DURABLE_PROCESSING_ENABLED", "true")
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", HEADERS["X-Telegram-Bot-Api-Secret-Token"])
    monkeypatch.setattr("balagh.main.build_runtime", lambda _settings, _client: runtime)
    return runtime, adapters


def telegram_update(
    update_id: int, *, sender: int = 42, button: str | None = None, **message: object
) -> dict[str, object]:
    chat = {"id": sender, "type": "private"}
    user = {"id": sender, "first_name": "Test"}
    if button:
        return {
            "update_id": update_id,
            "callback_query": {
                "id": str(update_id),
                "from": user,
                "data": button,
                "message": {"chat": chat},
            },
        }
    return {"update_id": update_id, "message": {"from": user, "chat": chat, **message}}


def post(client: TestClient, update_id: int, **message: Any) -> dict[str, Any]:
    response = client.post(WEBHOOK, headers=HEADERS, json=telegram_update(update_id, **message))
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()
    return result


def action(prompt: dict[str, Any], prefix: str) -> str:
    result = [
        row[0]["callback_data"]
        for row in prompt["reply_markup"]["inline_keyboard"]
        if row[0].get("callback_data", "").startswith(prefix)
    ]
    assert len(result) == 1
    return str(result[0])


def open_draft(client: TestClient, *, offset: int = 0, sender: int = 42) -> None:
    menu = post(client, offset + 1, sender=sender, text="/start")
    categories = post(client, offset + 2, sender=sender, button=action(menu, "new"))
    post(
        client,
        offset + 3,
        sender=sender,
        button=action(categories, "c" + category_button_suffix(categories)),
    )


def category_button_suffix(prompt: dict[str, Any]) -> str:
    # Category actions contain a compact UUID before the colon, unlike cancel.
    for row in prompt["reply_markup"]["inline_keyboard"]:
        value = str(row[0]["callback_data"]).partition(":")[0]
        if len(value) == 23 and value.startswith("c"):
            return value[1:]
    raise AssertionError("Category button missing")


def test_navigation_edits_committed_step_and_rejects_stale_button(
    services: tuple[Runtime, LocalAdapters],
) -> None:
    with TestClient(app) as client:
        menu = post(client, 1, text="/start")
        categories = post(client, 2, button=action(menu, "new"))
        chosen = action(categories, "c" + category_button_suffix(categories))

        def tap(update_id: int) -> dict[str, Any]:
            response = client.post(
                WEBHOOK,
                headers=HEADERS,
                json={
                    "update_id": update_id,
                    "callback_query": {
                        "id": str(update_id),
                        "from": {"id": 42},
                        "data": chosen,
                        "message": {"message_id": 5, "chat": {"id": 42, "type": "private"}},
                    },
                },
            )
            assert response.status_code == 200
            result: dict[str, Any] = response.json()
            return result

        updated = tap(3)
        assert updated["method"] == "editMessageText" and updated["message_id"] == 5
        assert "٢/٥" in updated["text"]
        stale = tap(4)
        assert stale["method"] == "sendMessage"
        assert "لا يخص المسودة الحالية" in stale["text"]
        assert "٢/٥" in stale["text"]


def test_durable_revision_round_trip(postgres: dict[str, str]) -> None:
    with psycopg.connect(make_conninfo(**postgres), autocommit=True) as connection:
        connection.execute("CREATE ROLE anon")
        connection.execute("CREATE ROLE authenticated")
        connection.execute(
            "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO anon, authenticated"
        )
    run_migration(postgres, "upgrade", "0001")
    tenant = seed(postgres)
    sql = run_migration(postgres, "upgrade", "0001:0002", "--sql")
    assert "CREATE TABLE public.ai_jobs" in sql
    assert "Operator O''Neil" in sql
    for _ in range(2):
        run_migration(postgres, "upgrade", "0002")
        with psycopg.connect(make_conninfo(**postgres)) as connection:
            assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == (
                "0002",
            )
            assert connection.execute("""
                SELECT metadata->>'deployer' FROM audit_logs
                WHERE metadata->>'revision' = '0002' ORDER BY created_at DESC LIMIT 1
            """).fetchone() == ("Operator O'Neil",)
            assert connection.execute("""
                SELECT bool_and(rowsecurity) FROM pg_tables
                WHERE tablename IN ('ai_jobs','notification_jobs','notification_logs',
                                    'image_analyses','draft_upload_intents')
            """).fetchone() == (True,)
            assert connection.execute("""
                SELECT has_table_privilege('anon','notification_jobs','SELECT'),
                       has_table_privilege('authenticated','image_analyses','SELECT')
            """).fetchone() == (False, False)
        run_migration(postgres, "downgrade", "0001")
        with psycopg.connect(make_conninfo(**postgres)) as connection:
            assert connection.execute("SELECT to_regclass('ai_jobs')").fetchone() == (None,)
            assert connection.execute("""
                SELECT metadata->>'direction', metadata->>'deployer'
                FROM audit_logs WHERE metadata->>'revision' = '0002'
                ORDER BY created_at DESC LIMIT 1
            """).fetchone() == ("downgrade", "Operator O'Neil")
            assert connection.execute(
                "SELECT code FROM municipalities WHERE id = %s", (tenant,)
            ).fetchone() == ("fixture",)


def test_voice_confirmation_advances_to_media_without_submission(
    postgres: dict[str, str], services: tuple[Runtime, LocalAdapters]
) -> None:
    with TestClient(app) as client:
        open_draft(client)
        transcript = post(client, 4, voice={"file_id": "voice", "duration": 2})
        assert "حفرة" in transcript["text"]
        media = post(client, 5, button=action(transcript, "voice:"))
        assert "ثلاث صور" in media["text"]
        with psycopg.connect(make_conninfo(**postgres)) as connection:
            assert connection.execute("SELECT count(*) FROM reports").fetchone() == (0,)


def test_voice_correction_cancel_and_expiry(
    postgres: dict[str, str], services: tuple[Runtime, LocalAdapters]
) -> None:
    with TestClient(app) as client:
        open_draft(client)
        transcript = post(client, 4, voice={"file_id": "voice", "duration": 2})
        edit = post(client, 5, button=action(transcript, "editvoice:"))
        restored = post(client, 6, button=action(edit, "resume:"))
        assert "حفرة" in restored["text"]
        invalid = post(client, 7, text="س" * 3001)
        assert "طويل" in invalid["text"] and "حفرة" in invalid["text"]
        corrected = post(client, 8, text="تسرّب مياه قرب المكتبة")
        assert "تسرّب" in corrected["text"] and action(corrected, "voice:")
        cancel = post(client, 9, button=action(corrected, "cancel:"))
        post(client, 10, button=action(cancel, "discard:"))
        open_draft(client, offset=10)
        transcript = post(client, 14, voice={"file_id": "voice", "duration": 2})
        corrected = post(client, 15, text="مياه أمام البلدية")
        with psycopg.connect(make_conninfo(**postgres)) as connection:
            connection.execute("UPDATE report_drafts SET expires_at=now() WHERE ended_at IS NULL")
        expired = post(client, 16, button=action(corrected, "voice:"))
        assert action(expired, "new") and "مياه" not in expired["text"]
        with psycopg.connect(make_conninfo(**postgres)) as connection:
            assert connection.execute("SELECT count(*) FROM reports").fetchone() == (0,)
            assert connection.execute(
                "SELECT count(*) FROM report_drafts WHERE ended_at IS NULL"
            ).fetchone() == (0,)


def test_voice_images_and_atomic_submission(
    postgres: dict[str, str],
    services: tuple[Runtime, LocalAdapters],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime, adapters = services

    async def interrupted_enqueue(_report: UUID) -> int:
        raise psycopg.OperationalError("simulated post-commit connection loss")

    with TestClient(app) as client:
        assert client.post(WEBHOOK, json=telegram_update(1, text="/start")).status_code == 403
        group = {
            "update_id": 1,
            "message": {
                "from": {"id": 42},
                "chat": {"id": -123, "type": "group"},
                "text": "/start",
            },
        }
        assert client.post(WEBHOOK, headers=HEADERS, json=group).json() == {"ok": True}
        open_draft(client)
        voice = post(client, 4, voice={"file_id": "voice", "duration": 2})
        assert "حفرة" in voice["text"]
        edit = post(client, 5, button=action(voice, "editvoice:"))
        assert "رسالة واحدة" in edit["text"]
        corrected = post(client, 6, text="  توجد حفرة كبيرة أمام المدرسة  ")
        assert "أمام المدرسة" in corrected["text"]
        quote = corrected["entities"][0]
        assert quote["type"] == "blockquote"
        start = quote["offset"] * 2
        assert (
            corrected["text"]
            .encode("utf-16-le")[start : start + 2 * quote["length"]]
            .decode("utf-16-le")
            == "  توجد حفرة كبيرة أمام المدرسة  "
        )
        assert action(corrected, "voice:") != action(voice, "voice:")
        stale = post(client, 7, button=action(voice, "voice:"))
        assert "لا يخص المسودة الحالية" in stale["text"] and "أمام المدرسة" in stale["text"]
        media = post(client, 8, button=action(corrected, "voice:"))
        assert "ثلاث صور" in media["text"]
        rejected = post(client, 9, photo=[{"file_id": "invalid"}])
        assert "تعذّر" in rejected["text"]
        for event in (10, 11, 12):
            post(client, event, photo=[{"file_id": "image"}])
        fourth = post(client, 13, photo=[{"file_id": "image"}])
        assert "الحد ثلاث صور" in fourth["text"]
        summary = post(client, 14, location={"latitude": 31.53, "longitude": 35.1})
        confirm = action(summary, "submit:")
        with psycopg.connect(make_conninfo(**postgres)) as connection:
            assert connection.execute("SELECT count(*) FROM reports").fetchone() == (0,)
        with monkeypatch.context() as mock:
            mock.setattr(runtime.intake.jobs, "reconcile_images", interrupted_enqueue)
            with ThreadPoolExecutor(max_workers=2) as pool:
                replies = list(pool.map(lambda n: post(client, n, button=confirm), (15, 16)))
            saved = [reply for reply in replies if "تم حفظ البلاغ" in reply["text"]]
            assert len(saved) == 1
            code = saved[0]["entities"][0]
            assert code["type"] == "code"
            assert saved[0]["text"][code["offset"] : code["offset"] + code["length"]].startswith(
                "BLG-"
            )
        assert post(client, 15, button=confirm) == {"ok": True}

    with psycopg.connect(make_conninfo(**postgres)) as connection:
        row = connection.execute(
            "SELECT description, normalized_description,status,input_method,asr_provider"
            " FROM reports"
        ).fetchall()
        assert row == [
            (
                "  توجد حفرة كبيرة أمام المدرسة  ",
                "توجد حفره كبيره امام المدرسه",
                "SUBMITTED",
                "VOICE",
                "fixture",
            )
        ]
        for table, count in (
            ("report_status_history", 1),
            ("notification_jobs", 1),
            ("report_attachments", 3),
            ("ai_jobs", 0),
        ):
            assert connection.execute(f"SELECT count(*) FROM {table}").fetchone() == (count,)

    async def recover() -> None:
        jobs = runtime.consumer.jobs
        await asyncio.gather(jobs.reconcile_images(), jobs.reconcile_images())
        assert await jobs.reconcile_images() == 0
        assert await runtime.consumer.process_one(Queue.NOTIFICATION)
        for _ in range(3):
            assert await runtime.consumer.process_one(Queue.IMAGE)
        assert not await runtime.consumer.process_one(Queue.IMAGE)

    asyncio.run(recover())
    assert len(adapters.deliveries) == 1 and "BLG-" in adapters.deliveries[0][1]
    assert {"5", "8", "15", "16"}.issubset(adapters.callback_acks)
    with psycopg.connect(make_conninfo(**postgres)) as connection:
        assert connection.execute("SELECT count(*) FROM image_analyses").fetchone() == (3,)

    refused = migrate(postgres, "downgrade", "0001")
    # Revision 0015 now protects the queued report scan before the 0002 guard runs.
    assert refused.returncode != 0
    guard = "RaiseException: Preserve report decisions and jobs with a forward repair"
    assert guard in refused.stderr


def test_text_fallback_expiry_and_restart(
    postgres: dict[str, str],
    services: tuple[Runtime, LocalAdapters],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime, adapters = services
    runtime.intake.asr = FailingASR()
    with TestClient(app) as client:
        open_draft(client)
        prompt = post(client, 4, voice={"file_id": "voice", "duration": 3})
        assert action(prompt, "retry:")
        post(client, 5, text="مشكلة مياه قرب المدرسة")
    # Replace the service as a process restart would, retaining only PostgreSQL state.
    restarted = replace(runtime.intake, asr=FixtureASR())
    monkeypatch.setattr(
        "balagh.main.build_runtime", lambda _settings, _client: Runtime(restarted, runtime.consumer)
    )
    with TestClient(app) as client:
        media_step = post(client, 6, text="/start")
        post(client, 7, button=action(media_step, "skip:"))
        clarification = post(client, 8, text="شارع")
        assert "معلم" in clarification["text"]
        summary = post(client, 9, text="لا أعرف المنطقة بالضبط")
        post(client, 10, button=action(summary, "submit:"))
        open_draft(client, offset=10, sender=43)
        cancelled = post(client, 14, sender=43, text="/cancel")
        post(client, 15, sender=43, button=action(cancelled, "discard:"))
        open_draft(client, offset=20, sender=44)
    with psycopg.connect(make_conninfo(**postgres)) as connection:
        assert connection.execute(
            "SELECT status,input_method,location_confidence FROM reports"
        ).fetchone() == ("NEEDS_INFORMATION", "TEXT", "UNKNOWN")
        connection.execute("UPDATE report_drafts SET expires_at=now() WHERE ended_at IS NULL")
    assert asyncio.run(expire_drafts(runtime.intake.database)) == 1
    assert asyncio.run(expire_drafts(runtime.intake.database)) == 0
    with psycopg.connect(make_conninfo(**postgres)) as connection:
        assert connection.execute(
            "SELECT count(*) FROM notification_jobs WHERE notification_type='DRAFT_EXPIRED'"
        ).fetchone() == (1,)
        assert connection.execute(
            "SELECT count(*) FROM telegram_conversations WHERE state='IDLE'"
        ).fetchone() == (3,)
        connection.execute("UPDATE report_drafts SET ended_at = now() - interval '8 days'")
    asyncio.run(purge_old_drafts(runtime.intake.database, adapters))
    with psycopg.connect(make_conninfo(**postgres)) as connection:
        assert connection.execute("SELECT count(*) FROM report_drafts").fetchone() == (0,)


def test_submission_reverses_when_notification_enqueue_fails(
    postgres: dict[str, str], services: tuple[Runtime, LocalAdapters]
) -> None:
    with TestClient(app) as client:
        open_draft(client)
        media_step = post(client, 4, text="مشكلة مياه قرب المدرسة")
        post(client, 5, button=action(media_step, "skip:"))
        summary = post(client, 6, location={"latitude": 31.5, "longitude": 35.1})
        confirm = action(summary, "submit:")
        with psycopg.connect(make_conninfo(**postgres)) as connection:
            connection.execute(
                "ALTER TABLE notification_jobs ADD CONSTRAINT test_reject_notification"
                " CHECK (false)"
            )
        failed = client.post(WEBHOOK, headers=HEADERS, json=telegram_update(7, button=confirm))
        assert failed.status_code == 503
        assert "CHECK" not in failed.text
        with psycopg.connect(make_conninfo(**postgres)) as connection:
            assert connection.execute("SELECT count(*) FROM reports").fetchone() == (0,)
            assert connection.execute("SELECT count(*) FROM report_status_history").fetchone() == (
                0,
            )
            assert connection.execute("SELECT state FROM telegram_conversations").fetchone() == (
                "AWAITING_CONFIRM",
            )
            connection.execute(
                "ALTER TABLE notification_jobs DROP CONSTRAINT test_reject_notification"
            )
        post(client, 7, button=confirm)
    with psycopg.connect(make_conninfo(**postgres)) as connection:
        assert connection.execute("SELECT count(*) FROM reports").fetchone() == (1,)


def test_job_claim_recovery_dead_letter_and_worker(
    postgres: dict[str, str],
    services: tuple[Runtime, LocalAdapters],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime, adapters = services
    with TestClient(app) as client:
        open_draft(client)
        post(client, 4, text="مشكلة مياه قرب المدرسة")
        media_step = post(client, 5, photo=[{"file_id": "image"}])
        post(client, 6, button=action(media_step, "done:"))
        summary = post(client, 7, location={"latitude": 31.5, "longitude": 35.1})
        post(client, 8, button=action(summary, "submit:"))

    async def exercise_worker() -> None:
        jobs = runtime.consumer.jobs
        competing = await asyncio.gather(
            jobs.claim(Queue.NOTIFICATION), jobs.claim(Queue.NOTIFICATION)
        )
        claims = [claim for claim in competing if claim]
        assert len(claims) == 1
        lost = claims[0]
        assert await jobs.renew(lost)
        async with jobs.database.transaction() as conn:
            await conn.execute("UPDATE notification_jobs SET lease_expires_at=now()")
        await jobs.recover()
        assert not await jobs.renew(lost)
        assert not await jobs.finish(lost, message_id=99)
        adapters.send_failure = True
        for _ in range(2):
            assert await runtime.consumer.process_one(Queue.NOTIFICATION)
            async with jobs.database.transaction() as conn:
                await conn.execute("UPDATE notification_jobs SET next_attempt_at=now()")
        assert not await runtime.consumer.process_one(Queue.NOTIFICATION)
        async with jobs.database.transaction() as conn:
            terminal = await (
                await conn.execute("SELECT id,status FROM notification_jobs")
            ).fetchone()
            assert terminal and terminal["status"] == "DEAD"
        assert await jobs.retry_dead_notification(terminal["id"], "operator-test")
        adapters.send_failure = False

        runtime.consumer.vision = InvalidVision()
        assert await runtime.consumer.process_one(Queue.IMAGE)
        async with jobs.database.transaction() as conn:
            image_job = await (
                await conn.execute("SELECT status,last_error FROM ai_jobs")
            ).fetchone()
            assert image_job == {"status": "RETRY_PENDING", "last_error": "invalid_provider_output"}
            await conn.execute("UPDATE ai_jobs SET run_after=now()")
        runtime.consumer.vision = FixtureVision()
        stopped = asyncio.Event()
        recover = jobs.recover
        attempts = 0

        async def recover_after_disconnect() -> None:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise psycopg.OperationalError("simulated loss of worker connection")
            await recover()

        monkeypatch.setattr(jobs, "recover", recover_after_disconnect)
        worker = asyncio.create_task(run(runtime.consumer, stopped))
        try:
            async with asyncio.timeout(10):
                while True:
                    async with jobs.database.transaction() as conn:
                        image = await (await conn.execute("SELECT status FROM ai_jobs")).fetchone()
                        notification = await (
                            await conn.execute("SELECT status FROM notification_jobs")
                        ).fetchone()
                    if image == {"status": "SUCCEEDED"} and notification == {"status": "SENT"}:
                        break
                    await asyncio.sleep(0.03)
        finally:
            stopped.set()
            await worker
        assert attempts >= 2

    asyncio.run(exercise_worker())
    with psycopg.connect(make_conninfo(**postgres)) as connection:
        assert connection.execute("SELECT count(*) FROM reports").fetchone() == (1,)
        assert connection.execute(
            "SELECT delivery_result FROM notification_logs ORDER BY attempt"
        ).fetchall() == [("LEASE_EXPIRED",), ("FAILED",), ("FAILED",), ("SENT",)]
        assert connection.execute(
            "SELECT count(*) FROM audit_logs WHERE action='NOTIFICATION_REQUEUED'"
        ).fetchone() == (1,)


def test_inflight_voice_replay_cannot_replace_a_newer_draft_step(
    postgres: dict[str, str],
    services: tuple[Runtime, LocalAdapters],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime, adapters = services
    started = Event()
    release = Event()
    progress = Event()

    async def failed_indicator(recipient: int) -> None:
        assert recipient == 42
        progress.set()
        raise AdapterError("rate_limited")

    monkeypatch.setattr(adapters, "typing", failed_indicator)

    class PausingASR:
        async def transcribe(self, audio: Media) -> MediaResult:
            started.set()
            assert await asyncio.to_thread(release.wait, 5)
            return await FixtureASR().transcribe(audio)

    runtime.intake.asr = PausingASR()
    with TestClient(app) as client, ThreadPoolExecutor(max_workers=1) as pool:
        open_draft(client)
        voice = {"file_id": "voice", "duration": 2}
        original = pool.submit(post, client, 4, voice=voice)
        try:
            assert started.wait(5)
            assert progress.wait(3)
            replay = client.post(WEBHOOK, headers=HEADERS, json=telegram_update(4, voice=voice))
            assert replay.status_code == 503
            newer = post(client, 5, text="مشكلة مياه قرب المدرسة")
            assert action(newer, "skip:")
        finally:
            release.set()
        delayed = original.result(timeout=5)
        assert "تغيرت المسودة" in delayed["text"]
        assert post(client, 4, voice=voice) == {"ok": True}
    with psycopg.connect(make_conninfo(**postgres)) as connection:
        assert connection.execute("SELECT count(*) FROM reports").fetchone() == (0,)
        assert connection.execute(
            "SELECT description,input_method,asr_outcome FROM report_drafts"
        ).fetchone() == ("مشكلة مياه قرب المدرسة", "TEXT", None)


def test_onboarding_and_concurrent_photos(
    postgres: dict[str, str],
    services: tuple[Runtime, LocalAdapters],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, adapters = services
    barrier = Barrier(2)
    download = adapters.download

    async def simultaneous_download(file_id: str, limit: int) -> bytes:
        await asyncio.to_thread(barrier.wait, 5)
        return await download(file_id, limit)

    with TestClient(app) as client:
        assert post(client, 91, sender=99, button="new") == {"ok": True}
        malformed = client.post(
            WEBHOOK, headers=HEADERS, json=telegram_update(92, sender=99, text="a\x00b")
        )
        assert malformed.status_code == 400
        with psycopg.connect(make_conninfo(**postgres)) as connection:
            assert connection.execute("SELECT count(*) FROM citizen_accounts").fetchone() == (0,)
        open_draft(client)
        post(client, 4, text="مشكلة مياه قرب المدرسة")
        monkeypatch.setattr(adapters, "download", simultaneous_download)
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda n: post(client, n, photo=[{"file_id": "image"}]), (5, 6)))
    with psycopg.connect(make_conninfo(**postgres)) as connection:
        assert connection.execute("SELECT media_count FROM report_drafts").fetchone() == (2,)
        assert connection.execute(
            "SELECT display_order FROM draft_attachments ORDER BY display_order"
        ).fetchall() == [(1,), (2,)]


def test_notification_cannot_send_another_citizens_reference(
    postgres: dict[str, str], services: tuple[Runtime, LocalAdapters]
) -> None:
    runtime, adapters = services
    with TestClient(app) as client:
        open_draft(client)
        post(client, 4, text="مشكلة مياه قرب المدرسة")
        post(client, 5, sender=43, text="/start")
        media = post(client, 6, text="/start")
        post(client, 7, button=action(media, "skip:"))
        location = post(client, 8, text="شارع")
        assert "معلم" in location["text"]
        summary = post(client, 9, text="قرب مدرسة البلدية")
        post(client, 10, button=action(summary, "submit:"))
    with psycopg.connect(make_conninfo(**postgres), autocommit=True) as connection:
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            connection.execute("""
                UPDATE notification_jobs SET recipient_citizen_id =
                    (SELECT id FROM citizen_accounts WHERE telegram_user_id = 43)
            """)
        connection.execute(
            """UPDATE notification_jobs SET payload = '{"reference": "LOCAL-UNTRUSTED"}'"""
        )
        report = connection.execute("SELECT reference,status FROM reports").fetchone()
        assert report is not None and report[1] == "SUBMITTED"
    assert asyncio.run(runtime.consumer.process_one(Queue.NOTIFICATION))
    assert len(adapters.deliveries) == 1
    recipient, message = adapters.deliveries[0]
    assert recipient == 42 and report[0] in message and "LOCAL-UNTRUSTED" not in message


def test_question_preserves_draft(
    services: tuple[Runtime, LocalAdapters], postgres: dict[str, str]
) -> None:
    runtime, _ = services
    runtime.intake.citizen_rag_enabled = True
    with TestClient(app) as client, psycopg.connect(make_conninfo(**postgres)) as conn:
        open_draft(client)
        before = conn.execute("SELECT id,client_nonce FROM report_drafts").fetchone()
        assert "اكتب سؤالك" in post(client, 4, button="ask")["text"]
        queued = post(client, 5, text="كيف أتابع بلاغي؟")
        assert "قائمة الانتظار" in queued["text"]
        assert [
            item["callback_data"]
            for row in queued["reply_markup"]["inline_keyboard"]
            for item in row
        ] == ["home"]
        assert post(client, 5, text="كيف أتابع بلاغي؟") == {"ok": True}
        assert "قيد المعالجة" in post(client, 6, text="/ask سؤال آخر")["text"]
        post(client, 7, button="ask")
        assert "وصف" in post(client, 8, text="/cancel")["text"]
        assert conn.execute("SELECT question FROM knowledge_questions").fetchall() == [
            ("كيف أتابع بلاغي؟",)
        ]
        runtime.intake.citizen_rag_enabled = False
        assert "غير متاحة" in post(client, 9, text="/start ask")["text"]
        assert "التتبع" in post(client, 10, text="/track")["text"]
        assert conn.execute("SELECT description FROM report_drafts").fetchone() == (None,)
        assert conn.execute("SELECT id,client_nonce FROM report_drafts").fetchone() == before


def test_language_selection_and_reporting(
    services: tuple[Runtime, LocalAdapters], postgres: dict[str, str]
) -> None:
    runtime, _ = services
    runtime.intake.citizen_rag_enabled = True
    runtime.intake.tracking_origin = "https://testserver"
    with TestClient(app) as client:
        assert "English" in str(post(client, 1, text="/start"))
        assert "Ask the Municipality" in str(post(client, 2, button="lang:en"))
        menu = post(client, 3, text="/start")
        assert "Welcome" in menu["text"]
        buttons = [row[0] for row in menu["reply_markup"]["inline_keyboard"]]
        assert {"text": "Open website", "url": "https://testserver"} in buttons
        assert action(menu, "track") == "track"
        assert "Roads" in str(post(client, 4, text="/report"))
        assert "Choose a category" in post(client, 5, text="/start")["text"]
        assert "Type your question" in post(client, 6, button="ask")["text"]
        assert "Choose a category" in post(client, 7, button="qback")["text"]
        assert "اختر" in post(client, 8, button="lang:ar")["text"]


def test_menu_shortcuts_follow_enabled_services(services: tuple[Runtime, LocalAdapters]) -> None:
    runtime, _ = services
    runtime.intake.citizen_rag_enabled = False
    with TestClient(app) as client:
        first = post(client, 1, text="/start")
        assert "ask" not in str(first) and "track" not in str(first)
        help_text = post(client, 2, button=action(first, "help"))["text"]
        assert "/ask" not in help_text and "/track" not in help_text

        runtime.intake.citizen_rag_enabled = True
        runtime.intake.tracking_origin = "https://testserver"
        menu = post(client, 3, button="lang:en")
        help_text = post(client, 4, button=action(menu, "help"))["text"]
        assert "/ask" in help_text and "/track" in help_text
        tracking = post(client, 5, button=action(menu, "track"))
        home = post(client, 6, button=action(tracking, "home"))
        post(client, 7, button=action(home, "ask"))
        waiting = post(client, 8, text="How do I report a leak?")
        assert "queued" in waiting["text"]
        choices = post(client, 9, button=action(waiting, "new"))
        assert "Choose a category" in choices["text"]
        assert "Resume" in post(client, 10, button="new")["text"]


def test_pool_reuses_clean_session_after_rollback(
    postgres: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    log = Mock()
    monkeypatch.setattr(logging.getLogger("balagh.processing.database"), "info", log)

    async def exercise() -> None:
        db = Database(make_conninfo(**postgres))
        async with db.pooled(max_size=1):
            with pytest.raises(RuntimeError):
                async with db.transaction() as conn:
                    pid = conn.info.backend_pid
                    await conn.execute("SET LOCAL application_name='temporary_test_label'")
                    await conn.execute("CREATE TEMP TABLE rollback_probe (id int)")
                    raise RuntimeError("rollback")
            db._sample_at -= 61
            async with db.transaction() as again:
                assert again.info.backend_pid == pid
                counters = log.call_args.kwargs["extra"]["fields"]
                assert counters["connections_num"] == 1 and counters["requests_num"] == 1
                assert all(isinstance(v, int) for v in counters.values())
                row = await (
                    await again.execute(
                        """SELECT current_setting('application_name') AS label,
                              to_regclass('pg_temp.rollback_probe') AS probe,
                              current_setting('statement_timeout') AS deadline"""
                    )
                ).fetchone()
                assert row and row["label"] != "temporary_test_label"
                assert row["probe"] is None and row["deadline"] == "5s"
            assert not again.closed
        assert again.closed

    asyncio.run(exercise())


def test_menu_uses_one_transaction_per_update(
    services: tuple[Runtime, LocalAdapters], monkeypatch: pytest.MonkeyPatch
) -> None:
    log = Mock()
    monkeypatch.setattr(logging.getLogger("balagh.processing.webhook"), "info", log)
    with TestClient(app) as client:
        menu = post(client, 1, text="/start")
        post(client, 2, text="/start")
        categories = post(client, 3, button=action(menu, "new"))
        assert category_button_suffix(categories)
    fields = [call.kwargs["extra"]["fields"] for call in log.call_args_list]
    assert len(fields) == 3 and all(s["db_transactions"] == 1 for s in fields)
    assert len({s["request_id"] for s in fields}) == 3
    print("Local first start / warm start / new report (ms)", [s["webhook_ms"] for s in fields])
