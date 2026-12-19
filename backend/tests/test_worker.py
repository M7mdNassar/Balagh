import asyncio
import selectors
import subprocess
import sys
from unittest.mock import AsyncMock, Mock

import pytest

from balagh import worker
from balagh.core.config import Settings
from balagh.processing.jobs import Queue


def test_notification_burst_shares_maintenance(monkeypatch: pytest.MonkeyPatch) -> None:
    stopped = asyncio.Event()
    consumer = Mock()
    consumer.jobs = AsyncMock()
    consumer.jobs.notification_health.return_value = {}

    async def deliver(queue: Queue) -> bool:
        assert queue == Queue.NOTIFICATION
        if consumer.process_one.await_count == 3:
            stopped.set()
        return True

    consumer.process_one = AsyncMock(side_effect=deliver)
    expire = AsyncMock()
    monkeypatch.setattr(worker, "expire_drafts", expire)
    monkeypatch.setattr(worker, "purge_old_drafts", AsyncMock())
    asyncio.run(worker.run(consumer, stopped, separate_images=True))
    assert consumer.process_one.await_count == 3
    consumer.jobs.recover.assert_awaited_once()
    consumer.jobs.reconcile_images.assert_awaited_once()
    expire.assert_awaited_once()


def test_worker_lifecycle() -> None:
    with subprocess.Popen(
        [sys.executable, "-m", "balagh.worker"], stderr=subprocess.PIPE, text=True
    ) as worker:
        try:
            assert worker.stderr is not None
            with selectors.DefaultSelector() as selector:
                selector.register(worker.stderr, selectors.EVENT_READ)
                assert selector.select(timeout=10), "Worker startup timed out"
            assert '"Worker started"' in worker.stderr.readline()
            worker.terminate()
            _, shutdown = worker.communicate(timeout=5)
            assert worker.returncode == 0
            assert '"Worker stopped"' in shutdown
        finally:
            if worker.poll() is None:
                worker.kill()


@pytest.mark.parametrize("workflow,auto_close", [(False, True), (True, False), (True, True)])
def test_worker_closure_requires_both_switches(
    monkeypatch: pytest.MonkeyPatch, workflow: bool, auto_close: bool
) -> None:
    assert not Settings().report_auto_close_enabled
    stopped = asyncio.Event()
    consumer = Mock()
    consumer.jobs = AsyncMock()
    consumer.jobs.notification_health.return_value = {}
    consumer.process_one = AsyncMock(return_value=True)
    close = AsyncMock()
    monkeypatch.setattr(worker, "expire_drafts", AsyncMock())
    monkeypatch.setattr(worker, "close_unanswered_reports", close)
    monkeypatch.setattr(
        worker, "purge_old_drafts", AsyncMock(side_effect=lambda *a, **kw: stopped.set())
    )
    asyncio.run(
        worker.run(consumer, stopped, workflow_enabled=workflow, auto_close_enabled=auto_close)
    )
    consumer.jobs.sample.assert_awaited_once_with(workflow)
    assert close.await_count == int(workflow and auto_close)
