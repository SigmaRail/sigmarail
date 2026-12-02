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
