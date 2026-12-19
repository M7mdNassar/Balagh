import asyncio
import logging
import signal
from contextlib import AsyncExitStack
from time import monotonic

import httpx2 as http
from psycopg import Error as DatabaseError

from balagh.analysis.groq import GroqReview
from balagh.analysis.service import Analysis
from balagh.core.config import Settings
from balagh.core.logging import configure_logging
from balagh.duplicates import run_scans
from balagh.knowledge.service import Knowledge
from balagh.processing.database import Database
from balagh.processing.groq import Groq
from balagh.processing.jobs import Consumer, Jobs, Queue
from balagh.processing.maintenance import close_unanswered_reports, expire_drafts, purge_old_drafts
from balagh.processing.runtime import build_consumer, provider_client

logger = logging.getLogger("balagh.worker")


async def run(
    consumer: Consumer,
    stopped: asyncio.Event,
    *,
    workflow_enabled: bool = False,
    auto_close_enabled: bool = False,
    separate_images: bool = False,
) -> None:
    jobs = consumer.jobs
    next_cleanup = 0.0
    next_reconcile = 0.0
    next_sample = 0.0
    outage_delay = 0
    while not stopped.is_set():
        processed = False
        try:
            # Maintenance is time-based. A burst of notifications should not
            # rerun both lease sweeps and draft expiry before every delivery.
            if monotonic() >= next_reconcile:
                await jobs.recover()
                await jobs.reconcile_images()
                await expire_drafts(jobs.database)
                next_reconcile = monotonic() + 10
            queues = (Queue.NOTIFICATION,) if separate_images else (Queue.NOTIFICATION, Queue.IMAGE)
            for queue in queues:
                if stopped.is_set():
                    break
                processed = await consumer.process_one(queue) or processed
            if not stopped.is_set() and (outage_delay or monotonic() >= next_sample):
                health = await jobs.notification_health()
                logger.info("worker_poll_succeeded", extra={"fields": health})
                next_sample = monotonic() + 60
                try:
                    await jobs.sample(workflow_enabled)
                except DatabaseError as error:
                    logger.warning("metrics_unavailable error=%s", type(error).__name__)
            if not stopped.is_set() and monotonic() >= next_cleanup:
                next_cleanup = monotonic() + 60
                if workflow_enabled and auto_close_enabled:
                    await close_unanswered_reports(jobs.database)
                await purge_old_drafts(jobs.database, consumer.storage, stopped=stopped)
            outage_delay = 0
        except DatabaseError as error:
            outage_delay = min(30, max(2, outage_delay * 2))
            logger.warning(
                "worker_database_unavailable",
                extra={
                    "fields": {
                        "error_class": type(error).__name__,
                        "retry_seconds": outage_delay,
                    }
                },
            )
            processed = False
        if not processed:
            try:
                await asyncio.wait_for(stopped.wait(), timeout=outage_delay or 2)
            except TimeoutError:
                pass


async def run_images(consumer: Consumer, stopped: asyncio.Event) -> None:
    while not stopped.is_set():
        try:
            if await consumer.process_one(Queue.IMAGE):
                continue
        except DatabaseError as error:
            logger.warning("image_database_unavailable error=%s", type(error).__name__)
        try:
            await asyncio.wait_for(stopped.wait(), timeout=2)
        except TimeoutError:
            pass


async def run_analysis(analysis: Analysis, stopped: asyncio.Event) -> None:
    next_reconcile = 0.0
    while not stopped.is_set():
        processed = False
        try:
            if monotonic() >= next_reconcile:
                await analysis.jobs.recover()
                await analysis.finalize_expired()
                await analysis.reconcile()
                next_reconcile = monotonic() + 10
            processed = await analysis.process_one()
        except DatabaseError as error:
            logger.warning("analysis_database_unavailable error=%s", type(error).__name__)
        if not processed:
            try:
                await asyncio.wait_for(stopped.wait(), timeout=2)
            except TimeoutError:
                pass


async def run_library(
    database: Database,
    settings: Settings,
    stopped: asyncio.Event,
    client: http.AsyncClient,
    health: dict[str, bool],
) -> None:
    try:
        from balagh.knowledge.editions import run_editions
        from balagh.knowledge.embeddings import VERSION, shared
        from balagh.knowledge.staff_search import run_searches

        if settings.balagh_embedding_model_dir:
            encoder = await asyncio.to_thread(shared, settings.balagh_embedding_model_dir)
            health["index"] = settings.citizen_lifecycle_enabled
            health["semantic"] = settings.report_workflow_enabled
            health["policy"] = health["analysis"]
            async with asyncio.TaskGroup() as tasks:
                if settings.citizen_lifecycle_enabled:
                    tasks.create_task(run_editions(database, encoder, VERSION, stopped))
                    generator = (
                        Groq(client, settings.groq_api_key.get_secret_value())
                        if settings.employee_rag_enabled and settings.groq_api_key
                        else None
                    )
                    health["employee"] = generator is not None
                    tasks.create_task(run_searches(database, encoder, VERSION, stopped, generator))
                if settings.report_workflow_enabled:
                    tasks.create_task(run_scans(database, stopped, encoder))
    except Exception as exc:
        for name in ("employee", "index", "semantic", "policy"):
            health[name] = False
        logger.error("library_unavailable error=%s", type(exc).__name__)


async def run_knowledge(
    knowledge: Knowledge, stopped: asyncio.Event, health: dict[str, bool]
) -> None:
    try:
        await knowledge.run(stopped, health)
    except (ImportError, OSError, RuntimeError, ValueError) as error:
        health["citizen"] = False
        # Missing or corrupt model assets must not stop delivery of report references.
        logger.error("knowledge_paused_model_unavailable error=%s", type(error).__name__)


async def main() -> None:
    settings = Settings()
    configure_logging(settings.worker_log_file)
    stopped = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stopped.set)
    logger.info(
        "Worker started",
        extra={
            "fields": {
                "workflow": settings.report_workflow_enabled,
                "auto_close": settings.report_workflow_enabled
                and settings.report_auto_close_enabled,
            }
        },
    )
    try:
        if not (settings.durable_processing_enabled or settings.report_analysis_enabled):
            await stopped.wait()
            return
        async with (
            provider_client() as client,
            AsyncExitStack() as resources,
        ):
            consumer = (
                build_consumer(settings, client) if settings.durable_processing_enabled else None
            )
            jobs = consumer.jobs if consumer else None
            if jobs is None and settings.processing_database_url:
                jobs = Jobs(Database(settings.processing_database_url.get_secret_value()))
            if jobs:
                await resources.enter_async_context(jobs.database.pooled())
            analysis = None
            if settings.report_analysis_enabled:
                if jobs and settings.use_fixture_adapters:
                    analysis = Analysis(jobs)
                elif jobs and settings.groq_api_key and settings.report_analysis_from:
                    from balagh.knowledge.service import Embedder

                    def local_model() -> Embedder:
                        from balagh.knowledge.embeddings import shared

                        directory = settings.balagh_embedding_model_dir
                        assert directory
                        return shared(directory)

                    analysis = Analysis(
                        jobs,
                        GroqReview(Groq(client, settings.groq_api_key.get_secret_value())),
                        eligible_from=settings.report_analysis_from,
                        encoder=local_model if settings.balagh_embedding_model_dir else None,
                    )
                else:
                    logger.warning("analysis_disabled_missing_configuration")
            knowledge = None
            if settings.citizen_rag_enabled and consumer:
                key, model_dir = settings.groq_api_key, settings.balagh_embedding_model_dir
                if key and model_dir and not settings.use_fixture_adapters:
                    knowledge = Knowledge(
                        consumer.jobs.database,
                        consumer.telegram,
                        Groq(client, key.get_secret_value()),
                        model_dir,
                    )
                else:
                    logger.warning("knowledge_disabled_missing_configuration")
            health = dict.fromkeys(("citizen", "index", "semantic", "employee", "policy"), False)
            health["analysis"] = analysis is not None and not settings.use_fixture_adapters
            async with asyncio.TaskGroup() as tasks:
                if knowledge:
                    tasks.create_task(run_knowledge(knowledge, stopped, health))
                if consumer:
                    if settings.report_workflow_enabled:
                        tasks.create_task(run_scans(consumer.jobs.database, stopped))
                    if (
                        settings.citizen_lifecycle_enabled or settings.report_workflow_enabled
                    ) and not settings.use_fixture_adapters:
                        tasks.create_task(
                            run_library(consumer.jobs.database, settings, stopped, client, health)
                        )
                    separate_images = settings.groq_vision_enabled and bool(settings.groq_api_key)
                    health["vision"] = separate_images and not settings.use_fixture_adapters
                    consumer.jobs.capabilities = health
                    if separate_images:
                        tasks.create_task(run_images(consumer, stopped))
                    tasks.create_task(
                        run(
                            consumer,
                            stopped,
                            workflow_enabled=settings.report_workflow_enabled,
                            auto_close_enabled=settings.report_auto_close_enabled,
                            separate_images=separate_images,
                        )
                    )
                if analysis:
                    tasks.create_task(run_analysis(analysis, stopped))
    finally:
        logger.info("Worker stopped")


if __name__ == "__main__":
    asyncio.run(main())
