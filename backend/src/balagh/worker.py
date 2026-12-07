import asyncio
import logging
import signal
from time import monotonic

import httpx2 as http
from psycopg import Error as DatabaseError

from balagh.analysis.service import Analysis
from balagh.core.config import Settings
from balagh.core.logging import configure_logging
from balagh.processing.database import Database
from balagh.processing.jobs import Consumer, Jobs, Queue
from balagh.processing.maintenance import close_unanswered_reports, expire_drafts, purge_old_drafts
from balagh.processing.runtime import build_consumer

logger = logging.getLogger("balagh.worker")


async def run(
    consumer: Consumer, stopped: asyncio.Event, *, workflow_enabled: bool = False
) -> None:
    jobs = consumer.jobs
    next_cleanup = 0.0
    next_reconcile = 0.0
    next_sample = 0.0
    outage_delay = 0
    while not stopped.is_set():
        processed = False
        try:
            await jobs.recover()
            if monotonic() >= next_reconcile:
                await jobs.reconcile_images()
                next_reconcile = monotonic() + 10
            await expire_drafts(jobs.database)
            for queue in (Queue.NOTIFICATION, Queue.IMAGE):
                if stopped.is_set():
                    break
                processed = await consumer.process_one(queue) or processed
            if not stopped.is_set() and (outage_delay or monotonic() >= next_sample):
                health = await jobs.notification_health()
                logger.info("worker_poll_succeeded", extra={"fields": health})
                next_sample = monotonic() + 60
            if not stopped.is_set() and monotonic() >= next_cleanup:
                next_cleanup = monotonic() + 60
                if workflow_enabled:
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


async def main() -> None:
    settings = Settings()
    configure_logging(settings.worker_log_file)
    stopped = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stopped.set)
    logger.info("Worker started")
    try:
        if not (settings.durable_processing_enabled or settings.report_analysis_enabled):
            await stopped.wait()
            return
        async with http.AsyncClient(timeout=8, follow_redirects=False, trust_env=False) as client:
            analysis = None
            if settings.report_analysis_enabled:
                dsn = settings.processing_database_url
                if not dsn or not settings.use_fixture_adapters:
                    raise ValueError("Analysis currently requires explicit fixture mode and a DSN.")
                analysis = Analysis(Jobs(Database(dsn.get_secret_value())))
            async with asyncio.TaskGroup() as tasks:
                if settings.durable_processing_enabled:
                    tasks.create_task(
                        run(
                            build_consumer(settings, client),
                            stopped,
                            workflow_enabled=settings.report_workflow_enabled,
                        )
                    )
                if analysis:
                    tasks.create_task(run_analysis(analysis, stopped))
    finally:
        logger.info("Worker stopped")


if __name__ == "__main__":
    asyncio.run(main())
