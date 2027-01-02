"""What a failed LEAN backtest leaves, as one record its report can show (#148).

A LEAN run that exits with an error writes no ``strategy_runs`` row, so its report used to be
``not_found``. The worker now records the failure as the run's ``algorithm_log`` artifact,
next to the order events and any partial version 3 sessions LEAN wrote:

- every runtime error LEAN raised, in order, from the engine log. The first is the cause:
  LEAN can re-fire a failed scheduled event before it stops, and the algorithm log keeps only
  the last error;
- the tail of the algorithm's own log (``<id>-log.txt``), which carries the stack;
- the partial LEAN statistics at the point of failure;
- how its container ended, from Docker: the exit code and whether it was killed for memory
  (``OOMKilled``, #197), when the worker saw it.

This record is evidence of a failed run, never a result: it has no metrics.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

FAILURE_KIND = "sigmarail.run_failure"
FAILURE_VERSION = 1
#: Lines of the algorithm log kept: enough for LEAN's runtime error and its stack.
LOG_TAIL_LINES = 80
#: Longest runtime error message kept, in characters.
MAX_MESSAGE = 2000

# Extensions.SetRuntimeError(): RuntimeError at 09/09/2025 13:00:00 UTC. Context: <context>
#   Python.Runtime.PythonException: <message>
_SET_RUNTIME_ERROR = re.compile(
    r"SetRuntimeError\(\): RuntimeError at (?P<at>[0-9/]+ [0-9:]+ UTC)\. Context: (?P<context>.*?)"
    r"(?: Python\.Runtime\.PythonException: | System\.\w+(?:\.\w+)*Exception: )(?P<message>.*)$"
)
_ALGORITHM_RUNTIME_ERROR = re.compile(r"^(?P<at>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) Runtime Error: (?P<message>.*)$")


def runtime_errors(engine_log: str) -> list[dict[str, str]]:
    """Every runtime error the LEAN engine recorded, in order, without duplicates."""
    errors: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for line in (engine_log or "").splitlines():
        match = _SET_RUNTIME_ERROR.search(line)
        if match is None:
            continue
        key = (match["at"], match["message"].strip())
        if key in seen:
            continue
        seen.add(key)
        errors.append({
            "at": match["at"],
            "context": match["context"].strip()[:MAX_MESSAGE],
            "message": match["message"].strip()[:MAX_MESSAGE],
        })
    return errors


_ENGINE_LINE = re.compile(r"(?:TRACE|ERROR):: (?P<text>.*)$")


def last_engine_step(engine_log: str) -> str | None:
    """The engine's last log line, skipping its periodic time-limit samples."""
    for line in reversed((engine_log or "").splitlines()):
        match = _ENGINE_LINE.search(line)
        if match is not None and "Isolator.ExecuteWithTimeLimit" not in line:
            return match["text"].strip()[:MAX_MESSAGE]
    return None


def algorithm_runtime_error(algorithm_log: str) -> dict[str, str] | None:
    """The runtime error line of the algorithm log (algorithm time), if any."""
    for line in (algorithm_log or "").splitlines():
        match = _ALGORITHM_RUNTIME_ERROR.match(line.strip())
        if match is not None:
            return {"at": match["at"], "message": match["message"].strip()[:MAX_MESSAGE]}
    return None


def build_failure_record(
    *,
    returncode: int | None,
    error_message: str,
    engine_log: str = "",
    algorithm_log: str = "",
    summary: Any = None,
    container: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The ``algorithm_log`` artifact for a failed run.

    ``container`` is ``{"oom_killed": bool | None, "oom_event": bool, "exit_code": int | None}``
    from Docker (``sigmarail_lab.container_watch``), or None when the worker did not see how the
    container ended.
    """
    errors = runtime_errors(engine_log)
    last = algorithm_runtime_error(algorithm_log)
    if not errors and last is not None:
        errors = [{"at": last["at"], "context": "", "message": last["message"]}]
    statistics = summary.get("statistics") if isinstance(summary, dict) else None
    tail = (algorithm_log or "").splitlines()[-LOG_TAIL_LINES:]
    step = last_engine_step(engine_log)
    exit_code = (container or {}).get("exit_code")
    exited = f", exit code {exit_code}" if exit_code is not None else ""
    after = f" after: {step}" if step else ""
    oom_killed = (container or {}).get("oom_killed")
    oom_event = bool((container or {}).get("oom_event"))
    if container and oom_killed:
        # #197: Docker's OOMKilled flag, so a memory kill is a fact, not a guess.
        cause = f"LEAN's container was killed for memory (OOMKilled{exited}){after}."
    elif container and oom_event and oom_killed is None:
        # #204: the oom event without the container's state: say only what Docker reported.
        cause = f"Docker reported an out-of-memory kill in LEAN's container{exited}{after}."
    elif errors:
        cause = errors[0]["message"]
    elif step and container is not None:
        memory = ("a process in it was killed for memory, but the container was not OOM-killed"
                  if oom_event else "it was not killed for memory")
        cause = f"LEAN stopped without a runtime error after: {step}. Its container exited ({memory}{exited})."
    elif step:
        # #188: LEAN can stop with no runtime error, for example when its container is killed
        # for memory; the engine's last step is the only evidence of where.
        cause = (f"LEAN stopped without a runtime error after: {step}. "
                 "The process was likely killed, for example out of memory.")
    else:
        cause = error_message
    return {
        "kind": FAILURE_KIND,
        "version": FAILURE_VERSION,
        "status": "failed",
        "returncode": returncode,
        "error_message": error_message,
        "cause": cause,
        "runtime_errors": errors,
        "last_engine_step": step,
        "algorithm_log_tail": tail,
        "partial_statistics": statistics if isinstance(statistics, dict) else None,
        "container": container,
    }


def failure_message(record: dict[str, Any]) -> str:
    """A one-line job error: the exit status and the first runtime error."""
    cause = record.get("cause") or ""
    base = record.get("error_message") or "LEAN failed"
    return f"{base}: {cause}" if cause and cause != base else base


def write_failure_record(
    output_path: Path,
    *,
    returncode: int | None,
    error_message: str,
    engine_log: str = "",
    container: dict[str, Any] | None = None,
) -> tuple[Path, dict[str, Any]]:
    """Build the failure record from a LEAN results folder and write it beside the results."""
    algorithm_logs = sorted(output_path.glob("*-log.txt"))
    algorithm_log = algorithm_logs[0].read_text(errors="replace") if algorithm_logs else ""
    summary = None
    summaries = sorted(output_path.glob("*-summary.json"))
    if summaries:
        try:
            summary = json.loads(summaries[0].read_text(errors="replace"))
        except (ValueError, RecursionError):
            summary = None
    engine_log = engine_log or ((output_path / "log.txt").read_text(errors="replace")
                                if (output_path / "log.txt").is_file() else "")
    record = build_failure_record(returncode=returncode, error_message=error_message,
                                  engine_log=engine_log, algorithm_log=algorithm_log, summary=summary,
                                  container=container)
    path = output_path / "sigmarail-run-failure.json"
    path.write_text(json.dumps(record, separators=(",", ":")), encoding="utf-8")
    return path, record


def recorder_arguments(
    *,
    run_id: str,
    strategy_id: str,
    period_start: str,
    period_end: str,
    failure_json: Path,
    output_path: Path,
    v3_sessions_json: Path | None = None,
) -> list[str]:
    """``insert_strategy_run.py`` arguments that record a failed run from its results folder."""
    args = ["--run-id", run_id, "--repo-name", strategy_id, "--period-start", period_start,
            "--period-end", period_end, "--failure-json", str(failure_json)]
    order_events = sorted(output_path.glob("*-order-events.json"))
    if order_events:
        args += ["--order-events-json", str(order_events[0])]
    if v3_sessions_json is not None and v3_sessions_json.is_file():
        args += ["--v3-sessions-json", str(v3_sessions_json)]
    return args


# --- A failed job's reason in words (#445) -----------------------------------------------------
#
# A failed job keeps the worker's error text (``error_message``): a LEAN exit with its first
# runtime error, a traceback from saving the results, a worker restart. ``failure_reason`` reads
# that text and says, in plain words, what kind of failure it was, what to do next and whether
# running it again may help. The text stays the evidence; the reason is read from it, so jobs that
# failed before this existed get one too. Local file paths are cut from the details.

#: Every reason code ``failure_reason`` returns, with its short label.
FAILURE_REASONS: dict[str, str] = {
    "out_of_memory": "Ran out of memory",
    "disk_full": "Ran out of disk space",
    "engine_stopped": "Engine stopped without an error",
    "result_too_large": "Result too large to store",
    "result_not_saved": "Result could not be saved",
    "worker_restarted": "Worker restarted",
    "data_service_error": "Data service error",
    "strategy_error": "Strategy error",
    "engine_error": "Engine error",
    "worker_error": "Worker error",
    "invalid_submission": "Submission incomplete",
    "unknown": "Failed",
}

#: Why the worker refuses a run without LEAN's own files, and what to do (#1541). The job stores
#: the two sentences together.
LEAN_FILES_MISSING = "This backtest didn't start because LEAN's market hours file or symbol file is missing."
LEAN_FILES_MISSING_NEXT = "Restart the backtest worker, then run the backtest again."

#: A capture file, its index or an answer missing or changed when the run read it (ADR 0159 rules 3 and 8): Python's
#: missing-file error, or ``CaptureFileError``, whose messages start with the file. The same words
#: and pattern are in Studio's ``runFailureWords.ts``.
_CAPTURE_FILE = r"capture/(?:index\.jsonl|failed\.json|request-\d+(?:\.answer)?\.json|(?:request-\d+/)?\d{4}-\d{2}-\d{2}\.json)"
_DATA_FILES_CHANGED = re.compile(rf"No such file or directory: '[^']*/{_CAPTURE_FILE}'|^{_CAPTURE_FILE} ")

#: The engine's refusal of a record larger than SigmaRail stores (``_check_record_size``). It is shown
#: as written; the same pattern is in Studio's ``runFailureWords.ts``.
_RECORD_TOO_LARGE = re.compile(
    r"This backtest was stopped after [\d,]+ of its [\d,]+ sessions because its session record would reach "
    r"about [\d,]+ MB, and SigmaRail stores up to [\d,]+ MB\.")

_SMALLER_RUN = "Shorten the date range or narrow the universe, then run it again."
_OPEN_LOG = "Open the execution log to see the error, then run it again."

# ClickHouse failed: the data service, not the strategy. Only these markers count inside a LEAN
# run, where a strategy's own exception may say "timeout" or "connection".
_CLICKHOUSE = re.compile(r"Received ClickHouse|ClickHouse(?:DataProvider|Error|Exception)|clickhouse_connect",
                         re.IGNORECASE)
# Outside LEAN (the worker, saving the results), a dropped connection or a timeout is the service's.
_DATA_SERVICE = re.compile(
    _CLICKHOUSE.pattern + r"|DatabaseError|OperationalError|Connection refused|Connection reset|timed out|Timeout",
    re.IGNORECASE,
)
# A worker exception that running again may clear: the host, Docker or the network, not the job.
_TRANSIENT_WORKER = re.compile(
    r"Backtest worker failed: (?:\w+\.)*(?:ConnectionError|ConnectionResetError|ConnectionRefusedError|TimeoutError|"
    r"OSError|DockerException|APIError|ReadTimeout|ConnectTimeout)\b"
)


def _reason(code: str, sentence: str, next_step: str, retry_may_help: bool) -> dict[str, Any]:
    return {
        "code": code,
        "label": FAILURE_REASONS[code],
        "sentence": sentence,
        "next_step": next_step,
        "retry_may_help": retry_may_help,
    }


def _classify(text: str) -> dict[str, Any]:
    if re.search(r"worker restarted while this job was running", text, re.IGNORECASE):
        return _reason("worker_restarted",
                       "The backtest worker restarted while this run was in progress, so it was stopped.",
                       "Run it again.", True)
    if re.match(r"Queued .*is missing its", text, re.IGNORECASE):
        return _reason("invalid_submission",
                       "The run was queued without its strategy, date range or run settings.",
                       "Submit it again from the strategy.", False)
    if text.startswith(LEAN_FILES_MISSING):
        return _reason("worker_error", LEAN_FILES_MISSING, LEAN_FILES_MISSING_NEXT, False)
    # Docker's own report of a memory kill (#197, #204): a fact, not a guess.
    if re.search(r"killed for memory \(OOMKilled|reported an out-of-memory kill", text, re.IGNORECASE):
        return _reason("out_of_memory", "The backtest ran out of memory and was stopped.", _SMALLER_RUN, False)
    if re.search(r"No space left on device", text, re.IGNORECASE) and not _CLICKHOUSE.search(text):
        return _reason("disk_full", "The backtest ran out of disk space and stopped.",
                       "Free disk space where backtests run, shorten the date range or narrow the universe, "
                       "then run it again.", False)
    if re.search(r"Artifact too large|too large \(>|Field value too long|TOO_LARGE|Request Entity Too Large",
                 text, re.IGNORECASE):
        return _reason("result_too_large",
                       "The backtest finished, but its results were too large to store.", _SMALLER_RUN, False)
    if text.startswith("Backtest result persistence failed"):
        if _DATA_SERVICE.search(text):
            return _reason("data_service_error",
                           "The backtest finished, but the data service failed while its results were saved.",
                           "Run it again in a few minutes.", True)
        return _reason("result_not_saved", "The backtest finished, but its results could not be saved.",
                       "Run it again. If it fails the same way, open the execution log and keep the run ID.", True)
    if text.startswith("Backtest worker failed"):
        if _DATA_SERVICE.search(text):
            return _reason("data_service_error", "The data service failed before the backtest could run.",
                           "Run it again in a few minutes.", True)
        if _TRANSIENT_WORKER.match(text):
            return _reason("worker_error", "The backtest worker failed before the run could finish.",
                           "Run it again. If it fails the same way, open the execution log.", True)
        return _reason("worker_error", "The backtest worker could not run this job.",
                       "See the details, then submit it again from the strategy.", False)
    if re.search(r"LEAN stopped without a runtime error", text):
        if re.search(r"likely killed|a process in it was killed for memory", text):
            return _reason("engine_stopped",
                           "The backtest engine stopped without reporting an error, most likely because it ran "
                           "out of memory.", _SMALLER_RUN, True)
        return _reason("engine_stopped", "The backtest engine stopped without reporting an error.",
                       "Open the execution log to see its last step, then run it again.", True)
    lean = re.match(r"lean exited rc=(-?\d+)(?::\s*(?P<cause>.*))?", text, re.IGNORECASE | re.DOTALL)
    if lean is not None:
        cause = (lean["cause"] or "").strip()
        if not cause:
            if lean.group(1) == "137":
                return _reason("engine_stopped",
                               "The backtest engine was killed (exit code 137), often because it ran out of memory.",
                               _SMALLER_RUN, True)
            return _reason("engine_error", f"The backtest engine stopped with an error (exit code {lean.group(1)}).",
                           _OPEN_LOG, True)
        if _CLICKHOUSE.search(cause):
            return _reason("data_service_error", "The data service failed while the backtest ran.",
                           "Run it again in a few minutes.", True)
        too_large = _RECORD_TOO_LARGE.search(cause)
        if too_large is not None:
            return _reason("result_too_large", too_large[0], _SMALLER_RUN, False)
        if _DATA_FILES_CHANGED.search(cause):
            return _reason("worker_error",
                           "The backtest stopped because its data files were missing or did not match what was "
                           "prepared.", "Run it again.", True)
        return _reason("strategy_error", "The strategy stopped with an error while the backtest ran.",
                       "Open the execution log to see where, fix the strategy, and run it again.", False)
    if re.search(r"Traceback \(most recent call last\)|\bRuntime Error\b|Exception:", text):
        return _reason("strategy_error", "The strategy stopped with an error while the backtest ran.",
                       "Open the execution log to see where, fix the strategy, and run it again.", False)
    return _reason("unknown", "The run stopped with an error.", "See the details or open the execution log.", False)


def failure_reason(status: str | None, error_message: str | None) -> dict[str, Any] | None:
    """A failed job's reason: code, label, sentence, next step, whether a retry may help, details.

    None unless ``status`` is ``failed``. ``details`` is the recorded error with local file paths
    cut to their file name, for a "Show details" control; None when nothing was recorded.
    """
    if str(status or "").strip().lower() != "failed":
        return None
    raw = str(error_message or "").strip()
    if not raw:
        reason = _reason("unknown", "The run stopped with an error, and no error message was recorded.",
                         "Open the execution log.", False)
        return reason | {"details": None}
    return _classify(raw) | {"details": without_local_paths(raw)}


# An absolute path: optional ``~`` or drive letter, a separator, then at least one folder. Only a
# user folder (after Users/ or home/) may hold spaces; other parts stop at a space, quote or
# colon. The lookbehinds keep words like "and/or" and URLs ("https://...") untouched, while a path
# after a colon (a Docker mount "a:/b", a PATH list) is still caught. Studio's
# ``runFailureWords.ts`` uses the same pattern.
_PART = r"""[^\s"'()<>,:\\/]+"""
_SEP = r"[\\/]"
_LOCAL_PATH = re.compile(
    rf"(?<![\w/.\\~])(?!(?<=:)//)(?:~|[A-Za-z]:)?{_SEP}"
    rf"(?:(?:Users|home){_SEP}{_PART}(?: {_PART})*{_SEP}(?:{_PART}{_SEP})*|(?:{_PART}{_SEP})+)"
    rf"(?:{_PART})?",
    re.IGNORECASE,
)
# A bare user folder ("/Users/bob", "C:\\Users\\bob"): its last part is the user's name.
_BARE_HOME = re.compile(r"^(?:~|[A-Za-z]:)?[\\/](?:Users|home)[\\/][^\\/]*[\\/]?$", re.IGNORECASE)


def without_local_paths(text: str) -> str:
    """Local file paths in an error, cut to their file name: no user or machine folders shown."""
    def cut(match: re.Match[str]) -> str:
        path = match.group(0)
        if _BARE_HOME.match(path):
            return "…/"
        name = re.split(r"[\\/]", path)[-1]
        return f"…/{name}" if name else "…/"

    return _LOCAL_PATH.sub(cut, text)
