"""The worker's log file, which outlives its container (#195, #1334)."""

import logging
import logging.config

import pytest

from sigmarail_studio_mcp.backtest_runner import runner, worker

# As Django's settings configure logging: root writes to the console only.
DJANGO_LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}


@pytest.fixture
def root_logging():
    """Give the test the root logger and put its handlers and level back afterwards."""
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    yield root
    for handler in root.handlers[:]:
        if handler not in handlers:
            handler.close()
    root.handlers[:] = handlers
    root.setLevel(level)


@pytest.mark.parametrize("configured_before_main", [False, True])
def test_worker_messages_reach_the_log_file_after_django_configures_logging(
    monkeypatch, tmp_path, root_logging, configured_before_main,
):
    log_file = tmp_path / "logs" / "backtest-worker.log"
    monkeypatch.setenv("SIGMARAIL_BACKTEST_WORKER_LOG", str(log_file))
    monkeypatch.setenv("SIGMARAIL_BACKTEST_WORKER_HEARTBEAT", str(tmp_path / "heartbeat"))
    monkeypatch.setattr("sys.argv", ["worker", "--once"])
    monkeypatch.setattr(worker.signal, "signal", lambda *_args: None)
    monkeypatch.setattr(worker, "_STOP", False)
    monkeypatch.setattr(worker, "_django_setup", lambda: logging.config.dictConfig(DJANGO_LOGGING))
    monkeypatch.setattr(runner, "preflight", lambda: {"ready": True})
    monkeypatch.setattr(worker, "_fail_orphaned_jobs", lambda *_args, **_kwargs: worker.logger.error("job job-1 failed"))
    monkeypatch.setattr(worker, "_claim_pending_job", lambda: None)
    root_logging.handlers[:] = []
    if configured_before_main:
        logging.config.dictConfig(DJANGO_LOGGING)

    assert worker.main() == 0

    # Each line is "date time,ms LEVEL message"; the clock is not fixed, so compare from the level on.
    assert [line.split(" ", 2)[2] for line in log_file.read_text().splitlines()] == [
        'INFO worker preflight: {"ready": true}',
        "ERROR job job-1 failed",
    ]
