"""A failed LEAN run's evidence (#148): runtime errors, log tail, partial statistics."""

from __future__ import annotations

import json

from sigmarail_lab.run_failure import (
    build_failure_record,
    failure_message,
    recorder_arguments,
    runtime_errors,
    write_failure_record,
)

# Shaped like run 2143c3bd's engine log: the decision raised, LEAN re-fired it at the next
# time step, and the repeat raised a different error.
ENGINE_LOG = "\n".join([
    "2026-12-01T22:43:10Z TRACE:: ClickHouseDataProvider.Fetch(): cache HIT equity/usa/daily/aaa.zip",
    "2026-12-01T22:43:25Z ERROR:: Extensions.SetRuntimeError(): Extensions.SetRuntimeError(): RuntimeError at "
    "09/09/2025 13:00:00 UTC. Context: Scheduled event: 'SPY: EveryDay: SPY: 30 min before MarketOpen' at "
    "9/9/2025 1:00:00 PM Python.Runtime.PythonException: AAA: no raw close for the decision date",
    "  File \"/LeanCLI/sigmarail_lab/v3/runtime.py\", line 351, in _price",
    "2026-12-01T22:43:25Z ERROR:: Extensions.SetRuntimeError(): Extensions.SetRuntimeError(): RuntimeError at "
    "09/09/2025 20:00:00 UTC. Context: Scheduled event: 'SPY: EveryDay: SPY: 30 min before MarketOpen' at "
    "9/9/2025 8:00:00 PM Python.Runtime.PythonException: session 2025-09-08 is not after 2025-09-08",
    "2026-12-01T22:43:25Z ERROR:: Extensions.SetRuntimeError(): Extensions.SetRuntimeError(): RuntimeError at "
    "09/09/2025 20:00:00 UTC. Context: Scheduled event: 'SPY: EveryDay: SPY: 30 min before MarketOpen' at "
    "9/9/2025 8:00:00 PM Python.Runtime.PythonException: session 2025-09-08 is not after 2025-09-08",
])
ALGORITHM_LOG = "\n".join([
    "2025-01-02 00:00:00 Launching analysis for 1 with LEAN Engine v2.5.0.0",
    "2025-09-09 16:00:00 Runtime Error: session 2025-09-08 is not after 2025-09-08",
    "  at begin_session",
    " in state.py: line 92",
    "2025-09-09 16:00:00 Algorithm Id:(1) completed in 601.47 seconds",
])
SUMMARY = {"statistics": {"Total Orders": "144", "End Equity": "105180.61"}}


def test_the_first_runtime_error_is_the_cause():
    errors = runtime_errors(ENGINE_LOG)

    assert [e["message"] for e in errors] == ["AAA: no raw close for the decision date",
                                              "session 2025-09-08 is not after 2025-09-08"]
    assert errors[0]["at"] == "09/09/2025 13:00:00 UTC"
    assert errors[0]["context"].startswith("Scheduled event: 'SPY: EveryDay")


def test_the_failure_record_keeps_the_cause_log_tail_and_partial_statistics():
    record = build_failure_record(returncode=1, error_message="lean exited rc=1", engine_log=ENGINE_LOG,
                                  algorithm_log=ALGORITHM_LOG, summary=SUMMARY)

    assert (record["kind"], record["status"], record["returncode"]) == ("sigmarail.run_failure", "failed", 1)
    assert record["cause"] == "AAA: no raw close for the decision date"
    assert record["algorithm_log_tail"][1].endswith("Runtime Error: session 2025-09-08 is not after 2025-09-08")
    assert record["partial_statistics"]["End Equity"] == "105180.61"
    assert failure_message(record) == "lean exited rc=1: AAA: no raw close for the decision date"


def test_without_an_engine_log_the_algorithm_log_error_is_used():
    record = build_failure_record(returncode=1, error_message="lean exited rc=1", algorithm_log=ALGORITHM_LOG)

    assert record["cause"] == "session 2025-09-08 is not after 2025-09-08"
    assert record["partial_statistics"] is None


def test_a_failure_with_no_runtime_error_keeps_the_exit_status():
    record = build_failure_record(returncode=137, error_message="lean exited rc=137")

    assert (record["cause"], record["runtime_errors"]) == ("lean exited rc=137", [])
    assert failure_message(record) == "lean exited rc=137"


def test_a_silent_stop_names_the_engines_last_step():
    # Run ffb971ec (#188): LEAN stopped during OnEndOfAlgorithm with no runtime error.
    engine_log = "\n".join([
        "2026-12-02T04:42:35.0958783Z TRACE:: Synchronizer.GetEnumerator(): Exited thread.",
        "2026-12-02T04:42:35.1211944Z TRACE:: AlgorithmManager.Run(): Firing On End Of Algorithm...",
        "2026-12-02T04:42:47.8260945Z TRACE:: Isolator.ExecuteWithTimeLimit(): Used: 806, Sample: 796, App: 4296",
    ])
    record = build_failure_record(returncode=1, error_message="lean exited rc=1", engine_log=engine_log)

    assert record["runtime_errors"] == []
    assert record["last_engine_step"] == "AlgorithmManager.Run(): Firing On End Of Algorithm..."
    assert record["cause"].startswith("LEAN stopped without a runtime error after: AlgorithmManager.Run(): Firing")
    assert "out of memory" in failure_message(record)


SILENT_LOG = "2026-12-02T04:42:35.1Z TRACE:: AlgorithmManager.Run(): Firing On End Of Algorithm..."


def test_docker_s_oom_flag_makes_a_memory_kill_a_fact():
    # #197: the container's OOMKilled state, from Docker, replaces "likely".
    record = build_failure_record(returncode=1, error_message="lean exited rc=1", engine_log=SILENT_LOG,
                                  container={"oom_killed": True, "exit_code": 137})

    assert record["container"] == {"oom_killed": True, "exit_code": 137}
    assert record["cause"] == ("LEAN's container was killed for memory (OOMKilled, exit code 137) after: "
                               "AlgorithmManager.Run(): Firing On End Of Algorithm....")
    assert "likely" not in failure_message(record)


def test_a_silent_stop_without_oom_says_it_was_not_a_memory_kill():
    record = build_failure_record(returncode=1, error_message="lean exited rc=1", engine_log=SILENT_LOG,
                                  container={"oom_killed": False, "exit_code": 1})

    assert record["cause"].endswith("Its container exited (it was not killed for memory, exit code 1).")
    assert "likely" not in record["cause"]


def test_an_oom_event_alone_is_reported_as_such():
    # #204: a child process killed for memory while the container itself was not OOM-killed.
    record = build_failure_record(returncode=1, error_message="lean exited rc=1", engine_log=SILENT_LOG,
                                  container={"oom_killed": False, "oom_event": True, "exit_code": 1})
    assert record["cause"].endswith(
        "Its container exited (a process in it was killed for memory, but the container was not OOM-killed, "
        "exit code 1).")

    # The event without the container's state: only what Docker reported.
    record = build_failure_record(returncode=1, error_message="lean exited rc=1", engine_log=SILENT_LOG,
                                  container={"oom_killed": None, "oom_event": True, "exit_code": 137})
    assert record["cause"] == ("Docker reported an out-of-memory kill in LEAN's container, exit code 137 after: "
                               "AlgorithmManager.Run(): Firing On End Of Algorithm....")


def test_a_runtime_error_stays_the_cause_when_the_container_was_not_oom_killed():
    record = build_failure_record(returncode=1, error_message="lean exited rc=1", engine_log=ENGINE_LOG,
                                  container={"oom_killed": False, "exit_code": 1})
    assert record["cause"] == "AAA: no raw close for the decision date"


def test_the_record_is_written_from_a_results_folder_and_recorded_with_its_artifacts(tmp_path):
    (tmp_path / "1-log.txt").write_text(ALGORITHM_LOG)
    (tmp_path / "1-summary.json").write_text(json.dumps(SUMMARY))
    (tmp_path / "1-order-events.json").write_text("[]")
    (tmp_path / "log.txt").write_text(ENGINE_LOG)
    sessions = tmp_path / "sigmarail-v3-sessions.json"
    sessions.write_text("{}")

    path, record = write_failure_record(tmp_path, returncode=1, error_message="lean exited rc=1")

    assert json.loads(path.read_text()) == record
    assert record["cause"] == "AAA: no raw close for the decision date"
    assert recorder_arguments(run_id="r", strategy_id="s", period_start="2025-01-02", period_end="2025-12-31",
                              failure_json=path, output_path=tmp_path, v3_sessions_json=sessions) == [
        "--run-id", "r", "--repo-name", "s", "--period-start", "2025-01-02", "--period-end", "2025-12-31",
        "--failure-json", str(path), "--order-events-json", str(tmp_path / "1-order-events.json"),
        "--v3-sessions-json", str(sessions)]
