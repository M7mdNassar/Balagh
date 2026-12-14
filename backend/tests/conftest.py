"""Shared local PostgreSQL 17 test fixture."""

import os
import subprocess
from collections.abc import Iterator
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from balagh.core.config import Settings


@pytest.fixture(autouse=True)
def disable_workstation_integrations(monkeypatch: pytest.MonkeyPatch) -> None:
    # Tests must never start processing against settings in a developer's .env.
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    monkeypatch.setenv("DURABLE_PROCESSING_ENABLED", "false")
    monkeypatch.setenv("STAFF_REVIEW_ENABLED", "false")
    monkeypatch.setenv("REPORT_ANALYSIS_ENABLED", "false")
    monkeypatch.setenv("REPORT_WORKFLOW_ENABLED", "false")
    monkeypatch.setenv("REPORT_AUTO_CLOSE_ENABLED", "false")
    monkeypatch.setenv("CITIZEN_LIFECYCLE_ENABLED", "false")
    monkeypatch.setenv("CITIZEN_RAG_ENABLED", "false")
    monkeypatch.setenv("GROQ_ASR_ENABLED", "false")
    monkeypatch.setenv("GROQ_VISION_ENABLED", "false")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)


@pytest.fixture
def postgres(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, str]]:
    binaries = os.environ.get("BALAGH_PG17_BIN")
    if not binaries:
        message = "Set BALAGH_PG17_BIN to run the disposable PostgreSQL 17 tests"
        if os.environ.get("CI", "").lower() == "true":
            pytest.fail(message, pytrace=False)
        pytest.skip(message)
    bin_path = Path(binaries).resolve()
    for binary in ("postgres", "initdb", "pg_ctl"):
        executable = bin_path / binary
        if not executable.is_file() or not os.access(executable, os.X_OK):
            pytest.fail(
                f"PostgreSQL binary is missing or not executable: {executable}", pytrace=False
            )
    assert subprocess.check_output([bin_path / "postgres", "--version"], text=True).startswith(
        "postgres (PostgreSQL) 17."
    )
    root = tmp_path_factory.mktemp("baseline")
    data = root / "data"
    with TemporaryDirectory(prefix="balagh-pg-", dir="/tmp") as socket_dir:
        with pytest.MonkeyPatch.context() as env:
            for key in tuple(os.environ):
                if key.startswith("PG"):
                    env.delenv(key)
            start_cluster(bin_path, data, root, socket_dir)
            try:
                yield {"host": socket_dir, "dbname": "postgres", "user": "balagh_test"}
            finally:
                subprocess.run(
                    [bin_path / "pg_ctl", "-D", data, "-w", "-m", "fast", "stop"],
                    check=True,
                    capture_output=True,
                )


def start_cluster(bin_path: Path, data: Path, root: Path, socket_dir: str) -> None:
    result = subprocess.run(
        [
            bin_path / "initdb",
            "-D",
            data,
            "-A",
            "trust",
            "-U",
            "balagh_test",
            "--no-locale",
            "--encoding=UTF8",
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    with (data / "postgresql.conf").open("a") as config:
        config.write(f"\nlisten_addresses = ''\nunix_socket_directories = '{socket_dir}'\n")
    log = root / "postgres.log"
    result = subprocess.run(
        [bin_path / "pg_ctl", "-D", data, "-l", log, "-w", "start"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, log.read_text() if log.exists() else result.stderr
