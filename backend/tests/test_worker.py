import selectors
import subprocess
import sys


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
