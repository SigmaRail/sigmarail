"""A failed LEAN run's evidence (#148): runtime errors, log tail, partial statistics."""

from __future__ import annotations

import json

import pytest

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


# --- A failed job's reason in words (#445) -----------------------------------------------------

from sigmarail_lab.run_failure import FAILURE_REASONS, failure_reason, without_local_paths  # noqa: E402

# The four errors #445 found in the live run list, as the worker stored them.
PERSISTENCE_TRACEBACK = (
    "Backtest result persistence failed: insert_strategy_run.py failed (rc=1): Traceback (most recent call last):\n"
    '  File "/Users/someone/FinanceProjects/sigmarail/trading_lab/scripts/insert_strategy_run.py", line 301, in <module>\n'
    "    raise SystemExit(main())\n"
    "RuntimeError: Artifact too large (> 15000000 bytes): "
    "/Users/someone/FinanceProjects/sigmarail/trading_lab/backtests/x/sigmarail-v3-sessions.json"
)
SILENT_STOP = (
    "lean exited rc=1: LEAN stopped without a runtime error after: ClickHouseDataProvider.Fetch(): cache MISS live. "
    "The process was likely killed, for example out of memory."
)
ORPHAN = (
    "Stopped because the backtest worker restarted while this job was running (worker w1 started at "
    "2026-12-07T10:00:00; the job's last update was 2026-12-07T09:58:00). Nothing follows a LEAN run after its "
    "worker restarts, so the run was stopped. Submit the backtest again."
)
WORKER_DATABASE = "Backtest worker failed: DatabaseError: Received ClickHouse exception, code: 241, MEMORY_LIMIT_EXCEEDED"


def test_each_failure_the_issue_found_has_a_reason_a_sentence_and_a_retry_answer():
    cases = {
        PERSISTENCE_TRACEBACK: ("result_too_large", "Result too large to store", False),
        SILENT_STOP: ("engine_stopped", "Engine stopped without an error", True),
        ORPHAN: ("worker_restarted", "Worker restarted", True),
        WORKER_DATABASE: ("data_service_error", "Data service error", True),
    }
    for error, (code, label, retry) in cases.items():
        reason = failure_reason("failed", error)
        assert (reason["code"], reason["label"], reason["retry_may_help"]) == (code, label, retry), error
        assert reason["sentence"].endswith(".") and "Traceback" not in reason["sentence"]
        assert reason["next_step"]
        assert reason["code"] in FAILURE_REASONS


def test_a_session_record_too_large_to_store_is_said_in_the_engines_own_sentence():
    sentence = ("This backtest was stopped after 2,410 of its 5,030 sessions because its session record would "
                "reach about 417 MB, and SigmaRail stores up to 200 MB.")
    next_step = "Shorten the date range or narrow the universe, then run it again."
    reason = failure_reason("failed", f"lean exited rc=1: RuntimeError: {sentence} {next_step}")
    assert (reason["code"], reason["sentence"], reason["next_step"], reason["retry_may_help"]) == (
        "result_too_large", sentence, next_step, False)


def test_the_details_keep_the_error_without_local_paths():
    reason = failure_reason("failed", PERSISTENCE_TRACEBACK)
    assert "Artifact too large (> 15000000 bytes)" in reason["details"]
    assert "…/insert_strategy_run.py" in reason["details"]
    assert "…/sigmarail-v3-sessions.json" in reason["details"]
    assert "/Users/" not in reason["details"] and "someone" not in reason["details"]


def test_docker_s_memory_kill_is_out_of_memory_and_a_silent_stop_says_most_likely():
    oom = build_failure_record(returncode=1, error_message="lean exited rc=1",
                               engine_log="2026-12-01T22:43:10Z TRACE:: step one",
                               container={"oom_killed": True, "oom_event": True, "exit_code": 137})
    reason = failure_reason("failed", failure_message(oom))
    assert reason["code"] == "out_of_memory"
    assert reason["label"] == "Ran out of memory"
    assert "Shorten the date range" in reason["next_step"]
    assert reason["retry_may_help"] is False  # #1235: the same run needs the same memory

    assert "most likely because it ran out of memory" in failure_reason("failed", SILENT_STOP)["sentence"]
    # The container exited, not killed for memory: no guess about memory.
    not_oom = build_failure_record(returncode=1, error_message="lean exited rc=1",
                                   engine_log="2026-12-01T22:43:10Z TRACE:: step one",
                                   container={"oom_killed": False, "oom_event": False, "exit_code": 1})
    reason = failure_reason("failed", failure_message(not_oom))
    assert reason["code"] == "engine_stopped"
    assert "memory" not in reason["sentence"]


def test_a_strategy_runtime_error_is_not_retried_and_a_data_error_is():
    record = build_failure_record(returncode=1, error_message="lean exited rc=1", engine_log=ENGINE_LOG,
                                  algorithm_log=ALGORITHM_LOG, summary=SUMMARY)
    reason = failure_reason("failed", failure_message(record))
    assert (reason["code"], reason["retry_may_help"]) == ("strategy_error", False)
    assert "fix the strategy" in reason["next_step"]

    data = failure_reason("failed", "lean exited rc=1: ClickHouseDataProvider.Fetch(): Connection refused")
    assert (data["code"], data["retry_may_help"]) == ("data_service_error", True)
    # A strategy's own exception that mentions a timeout stays the strategy's.
    for cause in ("Python.Runtime.PythonException: Timeout waiting for fill", "KeyError: 'timed out'"):
        assert failure_reason("failed", f"lean exited rc=1: {cause}")["code"] == "strategy_error"


def test_a_missing_or_changed_data_file_is_not_the_strategys_error(tmp_path):
    """#1642: the errors a decision raises for its date's file, as LEAN's engine log records them."""
    from datetime import date

    from sigmarail_lab.v3.run_requests import RunRequests
    from sigmarail_lab.v3.runtime import Capture, CaptureFileError

    path = tmp_path / "capture" / "2024-01-03.json"
    with pytest.raises(FileNotFoundError) as missing:
        path.read_bytes()
    capture = Capture.from_json({"kind": "sigmarail.universe_capture", "version": 2, "fields": [], "members": {}})
    with pytest.raises(CaptureFileError) as changed:
        capture.add_date_file(b"{}", data_date=date(2024, 1, 3), sha256="sha256:aa")

    # A request the worker didn't answer, or couldn't (ADR 0159 rule 8).
    requests = RunRequests(tmp_path, b"", wait_seconds=0)
    with pytest.raises(CaptureFileError) as late:
        requests.files("2024-01-03", {"AAA"})
    (tmp_path / "failed.json").write_text('{"request":2,"reason":"builtins.TimeoutError"}')
    with pytest.raises(CaptureFileError) as failed:
        requests.files("2024-01-03", {"AAA"})
    with pytest.raises(CaptureFileError) as gone:
        requests._read("request-0001/2024-01-03.json")

    for error in (missing.value, changed.value, late.value, failed.value, gone.value):
        log = ("2026-12-28T10:00:00Z ERROR:: Extensions.SetRuntimeError(): Extensions.SetRuntimeError(): RuntimeError "
               "at 01/04/2024 14:00:00 UTC. Context: Scheduled event: 'SPY: EveryDay: SPY: 30 min before MarketOpen' "
               f"at 1/4/2024 2:00:00 PM Python.Runtime.PythonException: {error}")
        record = build_failure_record(returncode=1, error_message="lean exited rc=1", engine_log=log)
        reason = failure_reason("failed", failure_message(record))
        assert (reason["code"], reason["sentence"], reason["next_step"], reason["retry_may_help"]) == (
            "worker_error",
            "The backtest stopped because its data files were missing or did not match what was prepared.",
            "Run it again.", True), error
    # Another missing file stays the strategy's error.
    other = "lean exited rc=1: [Errno 2] No such file or directory: '/LeanCLI/other.json'"
    assert failure_reason("failed", other)["code"] == "strategy_error"


def test_bare_exits_saving_failures_and_submissions_have_their_own_reasons():
    assert failure_reason("failed", "lean exited rc=3")["sentence"] == (
        "The backtest engine stopped with an error (exit code 3).")
    assert failure_reason("failed", "lean exited rc=137")["code"] == "engine_stopped"
    saving = failure_reason("failed", "Backtest result persistence failed: No *-summary.json found in /tmp/x")
    assert (saving["code"], saving["retry_may_help"]) == ("result_not_saved", True)
    assert saving["details"] == "Backtest result persistence failed: No *-summary.json found in …/x"
    worker = failure_reason("failed", "Backtest worker failed: ValueError: bad snapshot")
    assert (worker["code"], worker["retry_may_help"]) == ("worker_error", False)
    docker = failure_reason("failed", "Backtest worker failed: docker.errors.APIError: 500 Server Error")
    assert (docker["code"], docker["retry_may_help"]) == ("worker_error", True)
    network = failure_reason("failed", "Backtest worker failed: OperationalError: connection timed out")
    assert (network["code"], network["retry_may_help"]) == ("data_service_error", True)
    queued = failure_reason("failed", "Queued version 3 backtest is missing its run spec.")
    assert (queued["code"], queued["retry_may_help"]) == ("invalid_submission", False)


def test_a_full_disk_is_named_wherever_the_run_met_it():
    """#1331: a long run keeps its captured rows on disk, so it can fill it."""
    for error in (
        "Backtest worker failed: OSError: [Errno 28] No space left on device",
        "Backtest result persistence failed: OSError: [Errno 28] No space left on device: '/tmp/x/report.json'",
        "lean exited rc=1: System.IO.IOException: No space left on device : '/Results/log.txt'",
    ):
        reason = failure_reason("failed", error)
        assert (reason["code"], reason["label"], reason["retry_may_help"]) == (
            "disk_full", "Ran out of disk space", False), error
        assert reason["sentence"] == "The backtest ran out of disk space and stopped."
        assert reason["next_step"] == ("Free disk space where backtests run, shorten the date range or narrow the "
                                       "universe, then run it again.")
    # ClickHouse's own disk is the data service's, and other system errors may still pass.
    service = failure_reason("failed", "Backtest worker failed: DatabaseError: Received ClickHouse exception, "
                                       "code: 243: No space left on device")
    assert (service["code"], service["retry_may_help"]) == ("data_service_error", True)
    other = failure_reason("failed", "Backtest worker failed: OSError: [Errno 5] Input/output error")
    assert (other["code"], other["retry_may_help"]) == ("worker_error", True)


def test_a_run_refused_for_a_missing_lean_file_says_so_and_what_to_do():
    """#1541: the refusal's own words, split into what happened and what to do."""
    refusal = ("This backtest didn't start because LEAN's market hours file or symbol file is missing. "
               "Restart the backtest worker, then run the backtest again.")
    assert failure_reason("failed", refusal) == {
        "code": "worker_error",
        "label": "Worker error",
        "sentence": "This backtest didn't start because LEAN's market hours file or symbol file is missing.",
        "next_step": "Restart the backtest worker, then run the backtest again.",
        "retry_may_help": False,  # not until the worker is restarted
        "details": refusal,
    }


def test_only_failed_jobs_have_a_reason_and_an_empty_error_says_so():
    assert failure_reason("cancelled", "Cancelled by user") is None
    assert failure_reason("done", "") is None
    assert failure_reason("running", None) is None
    empty = failure_reason("failed", "")
    assert (empty["code"], empty["details"]) == ("unknown", None)
    assert "no error message was recorded" in empty["sentence"]
    odd = failure_reason("FAILED", "something odd")
    assert (odd["code"], odd["details"]) == ("unknown", "something odd")


def test_local_paths_of_every_kind_are_cut_to_their_file_name():
    # The same cases as Studio's runFailureWords.test.ts.
    cases = {
        "at /home/runner/work/x/algo.py and C:\\Users\\a\\b.cs": "at …/algo.py and …/b.cs",
        "see /private/tmp/lean/out/log.txt.": "see …/log.txt.",
        'File "/Users/Mark Diggory/code/a.py", line 3': 'File "…/a.py", line 3',
        "at C:\\Users\\Bob Smith\\a.cs": "at …/a.cs",
        "~/code/a.py /LeanCLI/main.py /data/equity/x.csv": "…/a.py …/main.py …/x.csv",
        "in /Lean/Launcher/Program.cs:line 12": "in …/Program.cs:line 12",
        "see https://host/home/x and/or rc=1": "see https://host/home/x and/or rc=1",
        "-v /Users/mark/data:/Users/mark/out": "-v …/data:…/out",
        "PATH=/usr/bin:/Users/mark/bin": "PATH=…/bin:…/bin",
        "path /home/mark/ is a dir": "path …/ is a dir",
        "Cannot write to /Users/bob because disk is full": "Cannot write to …/ because disk is full",
        "C:\\Users\\bob and /users/A B/x/f.py": "…/ and …/f.py",
        "read /Users/mark/a.csv then failed in step 2/3": "read …/a.csv then failed in step 2/3",
        "in /app/run.py line 3 and then the 1/2 ran": "in …/run.py line 3 and then the 1/2 ran",
    }
    for text, expected in cases.items():
        assert without_local_paths(text) == expected, text
