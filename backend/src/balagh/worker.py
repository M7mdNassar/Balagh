import asyncio
import logging
import signal

from balagh.core.config import Settings
from balagh.core.logging import configure_logging


async def main() -> None:
    Settings()
    configure_logging()
    logger = logging.getLogger("balagh.worker")
    stopped = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stopped.set)
    logger.info("Worker started")
    await stopped.wait()
    logger.info("Worker stopped")


if __name__ == "__main__":
    asyncio.run(main())
