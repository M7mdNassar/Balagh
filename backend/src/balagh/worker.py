import asyncio
import logging
import signal
from time import monotonic

import httpx2 as http
from psycopg import Error as DatabaseError

from balagh.core.config import Settings
from balagh.core.logging import configure_logging
from balagh.processing.jobs import Consumer, Queue
from balagh.processing.maintenance import expire_drafts, purge_old_drafts
from balagh.processing.runtime import build_runtime

logger = logging.getLogger("balagh.worker")


async def run(consumer: Consumer, stopped: asyncio.Event) -> None:
    jobs = consumer.jobs
    next_cleanup = 0.0
    next_reconcile = 0.0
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
            if not stopped.is_set() and monotonic() >= next_cleanup:
                next_cleanup = monotonic() + 60
                await purge_old_drafts(jobs.database, consumer.storage)
        except DatabaseError as error:
            logger.warning("worker_database_unavailable error=%s", type(error).__name__)
            processed = False
        if not processed:
            try:
                await asyncio.wait_for(stopped.wait(), timeout=2)
            except TimeoutError:
                pass


async def main() -> None:
    settings = Settings()
    configure_logging()
    stopped = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stopped.set)
    logger.info("Worker started")
    try:
        if not settings.durable_processing_enabled:
            await stopped.wait()
            return
        async with http.AsyncClient(timeout=8, follow_redirects=False, trust_env=False) as client:
            await run(build_runtime(settings, client).consumer, stopped)
    finally:
        logger.info("Worker stopped")


if __name__ == "__main__":
    asyncio.run(main())
