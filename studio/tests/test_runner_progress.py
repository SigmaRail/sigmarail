"""The backtest worker's run progress and provenance (#861, #862)."""

from __future__ import annotations

import json
import sys
import types

import pytest
from sigmarail_studio_mcp.backtest_runner import runner
from sigmarail_studio_mcp.backtest_runner import v3 as v3_jobs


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
    monkeypatch.setitem(sys.modules, "apps.sigmarail_bridge", types.ModuleType("apps.sigmarail_bridge"))
    monkeypatch.setitem(sys.modules, "apps.sigmarail_bridge.models", models)

    assert runner._update_postgres_job("job", status="running", stage="report", sessions_done=70,
                                       sessions_total=122, current_sim_date="2025-03-14", unlisted=1)
    assert stored["progress"] == {"stage": "report", "sessions_done": 70, "sessions_total": 122,
                                  "current_sim_date": "2025-03-14"}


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
