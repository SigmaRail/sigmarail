"""The backtest worker's run progress and provenance (#861, #862)."""

from __future__ import annotations

import contextlib
import json
import sys
import types
from datetime import datetime

import pytest
from sigmarail_studio_mcp.backtest_runner import runner
from sigmarail_studio_mcp.backtest_runner import v3 as v3_jobs
from sigmarail_studio_mcp.backtest_runner import worker


def _progress(tmp_path, **fields):
    data = {"kind": "sigmarail.v3.progress", "version": 1, "session": "2025-03-14",
            "sessions_done": 70, "sessions_total": 122, "decide": "at_close", **fields}
    (tmp_path / v3_jobs.PROGRESS_ARTIFACT).write_text(json.dumps(data))


# ----- #861: the session being simulated ---------------------------------------------------------


def test_the_harness_progress_file_gives_the_session_being_simulated(tmp_path):
    _progress(tmp_path)
    progress = runner._read_sim_progress(tmp_path)
    assert progress == {"sessions_done": 70, "sessions_total": 122, "session": "2025-03-14"}
    assert runner._sim_progress_line(progress) == "Simulating 2025-03-14, session 70 of 122"


def test_after_the_last_session_lean_is_finishing(tmp_path):
    """LEAN writes its results and shuts down after the last session (18 s on a staging run)."""
    _progress(tmp_path, sessions_done=42, sessions_total=42, session="2025-04-30")
    assert runner._sim_progress_line(runner._read_sim_progress(tmp_path)) == (
        "Simulated all 42 sessions; LEAN is finishing")


@pytest.mark.parametrize("phase, line", [
    ("members", "Preparing data: Universe rows, 12 of 42 sessions"),
    ("others", "Preparing data: rows for tickers the Universe lists during the run, 12 of 42 sessions"),
])
def test_the_capture_reads_in_plain_words(phase, line):
    """#871: no phase codes in the status line."""
    assert runner._capture_progress_line(phase, 12, 42) == line


def test_a_harness_without_a_progress_file_keeps_its_log_line():
    """Review: only the version 3 harness writes the file; any other run shows LEAN's log line."""
    line = "Processing algorithm: 40% complete"
    assert runner._status_line(None, line, writes_progress=False) == line
    assert runner._status_line(None, "", writes_progress=False) == "Starting the LEAN engine"
    # Version 3 before its first session: plain words, not the raw log (#861).
    assert runner._status_line(None, line, writes_progress=True) == "Starting the LEAN engine"
    sim = {"sessions_done": 3, "sessions_total": 42, "session": "2025-03-05"}
    assert runner._status_line(sim, line, writes_progress=True) == "Simulating 2025-03-05, session 3 of 42"


def test_before_the_first_session_the_engine_is_starting(tmp_path):
    assert runner._read_sim_progress(tmp_path) is None
    assert runner._sim_progress_line(None) == "Starting the LEAN engine"


@pytest.mark.parametrize("fields", [
    {"sessions_total": 0}, {"sessions_done": "70"}, {"session": "not a date"}, {"sessions_total": None},
])
def test_a_malformed_progress_file_reads_as_none(tmp_path, fields):
    _progress(tmp_path, **fields)
    assert runner._read_sim_progress(tmp_path) is None


def test_a_half_written_progress_file_reads_as_none(tmp_path):
    (tmp_path / v3_jobs.PROGRESS_ARTIFACT).write_text('{"sessions_done": 7')
    assert runner._read_sim_progress(tmp_path) is None


def _stub_short_database_use(monkeypatch):
    """The backend's helper, for tests that stub Django; what it does is tested in the backend."""
    monkeypatch.setitem(sys.modules, "common", types.ModuleType("common"))
    monkeypatch.setitem(sys.modules, "common.database",
                        types.SimpleNamespace(short_database_use=contextlib.nullcontext))


def test_the_stored_progress_keeps_the_session_counts_and_the_report_stage(monkeypatch):
    """The backend serves ``sessions`` from these keys; the worker drops keys it doesn't list."""
    stored = {}

    class _Jobs:
        def filter(self, **criteria):
            return self

        def update(self, **updates):
            stored.update(updates)
            return 1

    models = types.SimpleNamespace(WorkspaceBacktestReference=types.SimpleNamespace(objects=_Jobs()))
    monkeypatch.setitem(sys.modules, "django", types.SimpleNamespace(setup=lambda: None))
    monkeypatch.setitem(sys.modules, "django.utils", types.SimpleNamespace(
        timezone=types.SimpleNamespace(now=lambda: "now")))
    monkeypatch.setitem(sys.modules, "apps", types.ModuleType("apps"))
    _stub_short_database_use(monkeypatch)
    monkeypatch.setitem(sys.modules, "apps.sigmarail_bridge", types.ModuleType("apps.sigmarail_bridge"))
    monkeypatch.setitem(sys.modules, "apps.sigmarail_bridge.models", models)

    assert runner._update_postgres_job("job", status="running", stage="report", sessions_done=70,
                                       sessions_total=122, current_sim_date="2025-03-14", unlisted=1)
    assert stored["progress"] == {"stage": "report", "sessions_done": 70, "sessions_total": 122,
                                  "current_sim_date": "2025-03-14"}


def _stub_django(monkeypatch, models):
    db = types.ModuleType("django.db")
    db.transaction = types.SimpleNamespace(atomic=contextlib.nullcontext)
    utils = types.ModuleType("django.utils")
    utils.timezone = types.SimpleNamespace(now=lambda: datetime(2026, 12, 10, 0, 18))
    monkeypatch.setitem(sys.modules, "django", types.ModuleType("django"))
    monkeypatch.setitem(sys.modules, "django.db", db)
    monkeypatch.setitem(sys.modules, "django.utils", utils)
    monkeypatch.setitem(sys.modules, "apps", types.ModuleType("apps"))
    _stub_short_database_use(monkeypatch)
    monkeypatch.setitem(sys.modules, "apps.sigmarail_bridge", types.ModuleType("apps.sigmarail_bridge"))
    monkeypatch.setitem(sys.modules, "apps.sigmarail_bridge.models", models)


def test_a_claimed_job_reads_as_being_prepared_from_the_claim(monkeypatch):
    """Without a stage a running job read as "Simulating" until its capture began (live check)."""
    reference = types.SimpleNamespace(
        job_id="job", ir_id="ir", status="pending", progress={}, error_message="",
        configuration={"start_date": "2025-03-03", "end_date": "2025-04-30", "strategy_schema_version": 3,
                       "v3_run_spec": {"start": "2025-03-03", "end": "2025-04-30"}},
        strategy_snapshot={"kind": "sigmarail.strategy"}, save=lambda update_fields: None)

    class _Query:
        def select_for_update(self, **kw):
            return self

        def filter(self, **kw):
            return self

        def order_by(self, *a):
            return self

        def first(self):
            return reference

    _stub_django(monkeypatch, types.SimpleNamespace(
        WorkspaceBacktestReference=types.SimpleNamespace(objects=_Query())))
    try:
        worker._claim_pending_job()
    except Exception:
        pass  # what follows the claim's save isn't under test
    assert reference.status == "running"
    assert (reference.progress["stage"], reference.progress["last_log_line"]) == ("capture", "Preparing the run")


# ----- #862: the code version a run used ---------------------------------------------------------


def test_without_a_checkout_the_run_records_the_revision_the_worker_was_built_from(tmp_path, monkeypatch):
    monkeypatch.setenv("SIGMARAIL_BUILD_REVISION", "9272fa56bf2a73cb7084ae3bb3ada05b2371563c")
    monkeypatch.setenv("SIGMARAIL_BUILD_BRANCH", "main")
    assert runner._engine_git_info(tmp_path / "lean") == ("9272fa56bf2a", "main")


@pytest.mark.parametrize("revision", ["unknown", ""])
def test_an_unknown_build_revision_records_none(tmp_path, monkeypatch, revision):
    monkeypatch.setenv("SIGMARAIL_BUILD_REVISION", revision)
    monkeypatch.setenv("SIGMARAIL_BUILD_BRANCH", "main")
    assert runner._engine_git_info(tmp_path / "lean") == ("", "")


@pytest.mark.parametrize("branch", ["unknown", ""])
def test_an_unrecorded_build_branch_is_recorded_as_unknown(tmp_path, monkeypatch, branch):
    """Review: an empty branch would be stored as the run row's "local" placeholder."""
    monkeypatch.setenv("SIGMARAIL_BUILD_REVISION", "9272fa56bf2a73cb7084ae3bb3ada05b2371563c")
    monkeypatch.setenv("SIGMARAIL_BUILD_BRANCH", branch)
    assert runner._engine_git_info(tmp_path / "lean") == ("9272fa56bf2a", "unknown")


def _stored_job(monkeypatch, current):
    """A job record whose progress is ``current``; returns what updates wrote."""
    stored = {}

    class _Jobs:
        def filter(self, **criteria):
            return self

        def values_list(self, *fields, flat=False):
            return types.SimpleNamespace(first=lambda: current)

        def update(self, **updates):
            stored.update(updates)
            return 1

    monkeypatch.setitem(sys.modules, "django", types.SimpleNamespace(setup=lambda: None))
    monkeypatch.setitem(sys.modules, "django.utils", types.SimpleNamespace(
        timezone=types.SimpleNamespace(now=lambda: "now")))
    monkeypatch.setitem(sys.modules, "apps", types.ModuleType("apps"))
    _stub_short_database_use(monkeypatch)
    monkeypatch.setitem(sys.modules, "apps.sigmarail_bridge", types.ModuleType("apps.sigmarail_bridge"))
    monkeypatch.setitem(sys.modules, "apps.sigmarail_bridge.models", types.SimpleNamespace(
        WorkspaceBacktestReference=types.SimpleNamespace(objects=_Jobs())))
    return stored


def test_the_report_stage_keeps_what_it_doesnt_restate(monkeypatch):
    """Review: without a progress file the report update must not drop the sessions and percent."""
    current = {"stage": "backtest", "sessions_done": 40, "sessions_total": 42, "progress_pct": 0.95,
               "last_log_line": "Simulating 2025-04-28, session 40 of 42"}
    stored = _stored_job(monkeypatch, current)
    assert runner._update_postgres_job("job", status="running", stage="report",
                                       last_log_line="Building the report", merge_progress=True)
    assert stored["progress"] == {**current, "stage": "report", "last_log_line": "Building the report"}


def test_other_updates_still_replace_the_progress(monkeypatch):
    stored = _stored_job(monkeypatch, {"stage": "capture", "capture_phase": "members"})
    assert runner._update_postgres_job("job", status="running", stage="backtest")
    assert stored["progress"] == {"stage": "backtest"}
