"""Populate's exit codes and its line in populate-runs.jsonl (#1256).

The populator here stands in for the database: these tests check what ``main()`` does with
the outcome of a run, not the run itself (that is ``test_lineage_driver_clickhouse.py``).
"""

from __future__ import annotations

import itertools
import json
import sys

import pytest

from sigmarail import lineage, populate, populate_runs

TRANSFORM = {
    "target": "daily_metrics", "pieces": 12, "stale": {"new": 12}, "chunks": 2,
    "retries": 1, "seconds": 3.5, "failed": False,
}


class StandInPopulator:
    """Answers what ``main()`` asks of a populator; ``outcome`` is what the run does."""

    outcome = "completed"

    def __init__(self, modules=None):
        self.client = None
        self.modules = modules
        self.build_id = 7
        self.run_transforms = []

    def _get_all_derived_tables(self):
        return ["daily_metrics"]

    @staticmethod
    def _lineage_enabled(requested):
        return True

    def populate_metrics(self, **options):
        self.run_transforms = [dict(TRANSFORM)]
        if self.outcome == "lock_held":
            raise lineage.PopulateLockHeld("/data/populate-sigmarail.lock", 1765800000.0)
        if self.outcome == "failed":
            self.run_transforms[0].update(failed=True)
            raise RuntimeError("daily_metrics: chunk 2020-05-15 to 2020-05-21 failed")
        return True


@pytest.fixture
def run_main(tmp_path, monkeypatch):
    """``main()`` with the stand-in populator, logs in ``tmp_path/logs`` and a fixed clock."""
    logs = tmp_path / "logs"
    logs.mkdir()
    monkeypatch.setenv("SIGMARAIL_LOG_DIR", str(logs))
    monkeypatch.setenv("SIGMARAIL_SKIP_SCHEMA", "1")
    times = itertools.cycle(["2026-12-15T01:00:00+00:00", "2026-12-15T02:30:00+00:00"])
    monkeypatch.setattr(populate_runs, "now_text", lambda: next(times))

    def run(*argv, outcome="completed"):
        stand_in = type("Run", (StandInPopulator,), {"outcome": outcome})
        monkeypatch.setattr(populate, "DataPopulator", stand_in)
        monkeypatch.setattr(sys, "argv", ["sigmarail-populate", *argv])
        return populate.main()

    return run, logs


def _lines(logs):
    path = logs / "populate-runs.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def test_a_completed_run_appends_one_line_with_its_transforms(run_main):
    run, logs = run_main

    assert run("--metrics", "all") == 0
    assert _lines(logs) == [{
        "build_id": 7, "started": "2026-12-15T01:00:00+00:00", "ended": "2026-12-15T02:30:00+00:00",
        "outcome": "completed", "exit_code": 0, "error": None, "lineage": True, "manual": False,
        "transforms": [TRANSFORM],
    }]


def test_a_failed_run_keeps_the_cause_and_the_counts_so_far(run_main):
    run, logs = run_main

    assert run("--metrics", "all", outcome="failed") == 1
    assert _lines(logs) == [{
        "build_id": 7, "started": "2026-12-15T01:00:00+00:00", "ended": "2026-12-15T02:30:00+00:00",
        "outcome": "failed", "exit_code": 1,
        "error": "daily_metrics: chunk 2020-05-15 to 2020-05-21 failed",
        "lineage": True, "manual": False, "transforms": [dict(TRANSFORM, failed=True)],
    }]


def test_a_held_lock_exits_75_and_says_since_when(run_main, capsys):
    run, logs = run_main

    assert run("--metrics", "all", outcome="lock_held") == 75
    out = capsys.readouterr().out
    assert "Skipped: another populate holds the lock, running since 2025-12-15 12:00:00 UTC." in out
    [line] = _lines(logs)
    assert (line["outcome"], line["exit_code"]) == ("lock_held", 75)


def test_a_record_that_cannot_be_written_keeps_the_exit_code(run_main, capsys):
    run, logs = run_main
    (logs / "sigmarail.log").touch()  # the log file exists and takes lines
    logs.chmod(0o500)  # no new file can be made in the folder
    try:
        assert run("--metrics", "all") == 0
        assert run("--metrics", "all", outcome="lock_held") == 75
    finally:
        logs.chmod(0o700)
    out = capsys.readouterr().out
    assert out.count("⚠️ The populate run record was not written to populate-runs.jsonl") == 2
    assert not (logs / "populate-runs.jsonl").exists()


@pytest.mark.parametrize("argv", [
    ("--metrics", "all", "--plan"),
    ("--register-views",),
    ("--tickers", "AAPL", "--rebuild", "--metrics", "all"),
])
def test_runs_that_populate_nothing_write_no_line(run_main, monkeypatch, argv):
    run, logs = run_main
    monkeypatch.setattr(populate, "register_all_transform_views", lambda client, modules: ([], []))

    run(*argv)
    assert _lines(logs) == []


def test_the_lock_names_its_holders_start(tmp_path):
    path = tmp_path / "populate-test.lock"
    with lineage.populate_lock(path):
        written = float(path.read_text().strip())
        with pytest.raises(lineage.PopulateLockHeld) as held:
            with lineage.populate_lock(path):
                pass
    assert held.value.since == written
    assert held.value.path == path


def test_a_lock_file_without_a_time_gives_no_start():
    held = lineage.PopulateLockHeld("/data/x.lock", None)
    assert populate._lock_held_line(held) == "Skipped: another populate holds the lock."
