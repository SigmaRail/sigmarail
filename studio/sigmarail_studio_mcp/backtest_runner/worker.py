"""Host-side worker for tenant-owned SigmaRail backtest jobs.

The worker runs beside Docker Desktop so LEAN CLI can launch one isolated
container for each job. The API and Apollo MCP remain in Compose; this process
only polls the PostgreSQL job queue and uses the configured ClickHouse client
for result artifacts.
"""

from __future__ import annotations

import argparse
import base64
import json
import logging
import os
import signal
import socket
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger("sigmarail.backtest.worker")
_LOG_FORMAT = "%(asctime)s %(levelname)s %(message)s"
_STOP = False


def _signal_stop(signum: int, _frame: Any) -> None:
    global _STOP
    logger.info("received signal %s; stopping the active backtest before shutdown", signum)
    _STOP = True


def _django_setup() -> None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    default_repo = Path(__file__).resolve().parents[3]
    repo_root = Path(os.environ.get("SIGMARAIL_REPO_ROOT") or default_repo).expanduser().resolve()
    backend_candidate = repo_root / "packages" / "backend"
    backend_root = str(backend_candidate if backend_candidate.is_dir() else Path("/app"))
    studio_candidate = repo_root / "studio"
    studio_root = str(studio_candidate if studio_candidate.is_dir() else repo_root)
    src_root = str(repo_root / "src")
    current = [part for part in os.environ.get("PYTHONPATH", "").split(os.pathsep) if part]
    os.environ["PYTHONPATH"] = os.pathsep.join(dict.fromkeys([backend_root, studio_root, src_root, *current]))
    for path in reversed([backend_root, studio_root, src_root]):
        if path not in sys.path:
            sys.path.insert(0, path)
    import django

    django.setup()


def _add_log_file() -> None:
    """Also write log messages to SIGMARAIL_BACKTEST_WORKER_LOG, which outlives the container (#195).

    Call it after _django_setup(): Django's logging settings remove the handlers added before it (#1334).
    """
    log_file = os.environ.get("SIGMARAIL_BACKTEST_WORKER_LOG", "").strip()
    if not log_file:
        return
    from logging.handlers import RotatingFileHandler

    Path(log_file).parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(log_file, maxBytes=20_000_000, backupCount=5)
    handler.setFormatter(logging.Formatter(_LOG_FORMAT))
    logging.getLogger().addHandler(handler)


def _heartbeat_path() -> Path:
    raw = os.environ.get("SIGMARAIL_BACKTEST_WORKER_HEARTBEAT", "").strip()
    return Path(raw).expanduser() if raw else Path.home() / ".sigmarail-studio" / "backtest-worker.heartbeat"


def _touch_heartbeat() -> None:
    path = _heartbeat_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.touch()
    path.chmod(0o600)


def _cancel_job_on_shutdown(
    job_id: str,
    run_finished: threading.Event,
    cancel_job: Any,
) -> None:
    """Cancel the active job when worker shutdown begins, allowing LEAN to stop."""
    while not run_finished.wait(0.25):
        if not _STOP:
            continue
        try:
            result = cancel_job(job_id)
            if result.get("cancelled") or result.get("status") in {"cancelled", "already_finished"}:
                logger.info("requested cancellation of active job %s during worker shutdown", job_id)
                return
            if result.get("error"):
                logger.error(
                    "could not cancel active job %s during worker shutdown: %s",
                    job_id,
                    result,
                )
                continue
            logger.error("could not cancel active job %s during worker shutdown: %s", job_id, result)
            return
        except Exception:
            logger.exception("could not cancel active job %s during worker shutdown", job_id)
            # Keep trying while the runner is alive so a transient database
            # error does not leave its sibling LEAN container orphaned.


ORPHAN_REASON = (
    "Stopped because the backtest worker restarted while this job was running (worker {worker_id} started "
    "at {started}; the job's last update was {last}). Nothing follows a LEAN run after its worker restarts, "
    "so the run was stopped. Submit the backtest again."
)
#: ``sigmarail_lab.run_failure`` reads "reported an out-of-memory kill" as ``out_of_memory``.
OUT_OF_MEMORY_REASON = (
    "The run was stopped because the backtest worker ran out of memory (the system reported an "
    "out-of-memory kill). The job's last update was {last}. Running it again unchanged may end the same way. "
    "Shorten the date range or narrow the universe to use less memory, then submit the backtest again."
)


def _previous_process_killed_for_memory(
    since: float, *, client: Any = None, container: str | None = None, now: float | None = None
) -> bool:
    """Whether Docker's events since ``since`` say a process of this container was killed for memory.

    Any process counts, not only the last: one that was killed may be followed by one that stopped
    before it could mark the job failed.

    The new process can't read this from ``docker inspect``: Docker clears ``OOMKilled`` and the
    exit code when it starts the container again (issue #1331). An ``oom`` event alone can be a
    child process, so the container must also have ended with exit code 137. False when Docker
    doesn't answer or no longer holds the events: the caller then says only that the worker
    restarted. Docker keeps only its last 256 events, for all containers together, so a kill
    followed by that many others is missed.
    """
    oom, exit_code, killed = False, None, False
    try:
        if client is None:
            import docker

            client = docker.from_env(timeout=10)
        try:
            for event in client.events(
                decode=True, since=int(since), until=int(time.time() if now is None else now),
                filters={"type": "container", "container": container or socket.gethostname(),
                         "event": ["oom", "die", "start"]},
            ):
                action = event.get("Action") or event.get("status")
                if action == "start":
                    oom, exit_code = False, None
                    continue
                if action == "oom":
                    oom = True
                elif action == "die":
                    exit_code = ((event.get("Actor") or {}).get("Attributes") or {}).get("exitCode")
                if oom and str(exit_code) == "137":
                    killed = True
        finally:
            client.close()
    except Exception:
        logger.warning("could not read why the previous worker process ended", exc_info=True)
        return False
    return killed


def _fail_orphaned_jobs(
    worker_id: str, *, stop_container: Any = None, release_slot: Any = None, killed_for_memory: Any = None
) -> list[str]:
    """Fail the jobs a previous process of this worker left ``running`` (issue #195).

    A worker runs one job at a time under a fixed ``RUNNER_ID``. When it starts, it is running
    nothing, so a job still marked ``running`` under its ID was orphaned by the previous process
    (a crash, a restart, a recreate). Nothing follows its LEAN run any more, so each is marked
    failed with the reason, its LEAN container is stopped if it outlived the worker, and then its
    Docker slot is given back. If the stop fails, the slot stays held until the container is
    gone. ``killed_for_memory`` is asked, with the time of the job's last update, whether a
    process was killed for memory since; the reason then says so (#1235). Returns their job IDs.
    """
    from django.db import transaction
    from django.utils import timezone as django_timezone

    from apps.sigmarail_bridge.models import WorkspaceBacktestReference

    now = django_timezone.now()
    failed: list[str] = []
    with transaction.atomic():
        orphans = list(
            WorkspaceBacktestReference.objects.select_for_update(skip_locked=True)
            .filter(status="running", progress__runner_id=worker_id)
            .order_by("created_at")
        )
        for reference in orphans:
            progress = reference.progress if isinstance(reference.progress, dict) else {}
            last = progress.get("last_heartbeat") or (reference.updated_at.isoformat() if reference.updated_at else "unknown")
            reference.status = "failed"
            if killed_for_memory is not None and killed_for_memory(reference.updated_at.timestamp()):
                reference.error_message = OUT_OF_MEMORY_REASON.format(last=last)
            else:
                reference.error_message = ORPHAN_REASON.format(worker_id=worker_id, started=now.isoformat(), last=last)
            progress.update({"completed_at": now.isoformat(), "orphaned": True})
            reference.progress = progress
            reference.save(update_fields=["status", "error_message", "progress", "updated_at"])
            failed.append(str(reference.job_id))
    for job_id in failed:
        logger.error("job %s was left running by a previous worker process; stopped and marked failed", job_id)
        stopped = True
        if stop_container is not None:
            try:
                stop_container(job_id)
            except Exception:
                stopped = False
                logger.exception("could not stop the LEAN container of orphaned job %s", job_id)
        if not stopped:
            # Its container may still run, so its Docker slot stays held; the slot counts as
            # stale only once that container is gone (sigmarail_lab.docker_slot).
            continue
        if release_slot is not None:
            try:
                release_slot(job_id)
            except Exception:
                logger.exception("could not release the Docker slot of orphaned job %s", job_id)
    return failed


def _stop_orphan_container(job_id: str) -> None:
    from sigmarail_studio_mcp.backtest_runner.runner import _stop_lean_container

    _stop_lean_container(job_id)


def _release_orphan_slot(job_id: str) -> None:
    from sigmarail_lab.docker_slot import release

    release(f"backtest-{job_id}")


def _claim_pending_job() -> dict[str, Any] | None:
    """Atomically reserve the oldest queued job and return its pinned inputs."""
    from django.db import transaction
    from django.utils import timezone as django_timezone

    from apps.sigmarail_bridge.models import WorkspaceBacktestReference
    from common.database import short_database_use

    logger.debug("beginning PostgreSQL queue claim")
    # Neither the wait for the next poll nor the run that follows needs the connection (#1254).
    with short_database_use(), transaction.atomic():
        logger.debug("querying pending backtest records")
        reference = (
            WorkspaceBacktestReference.objects.select_for_update(skip_locked=True)
            .filter(status="pending")
            .order_by("created_at")
            .first()
        )
        logger.debug("queue query completed; pending_job=%s", bool(reference))
        if reference is None:
            return None

        configuration = reference.configuration if isinstance(reference.configuration, dict) else {}
        strategy = reference.strategy_snapshot
        start_date = str(configuration.get("start_date") or "").strip()
        end_date = str(configuration.get("end_date") or "").strip()
        if not isinstance(strategy, dict) or not start_date or not end_date:
            reference.status = "failed"
            reference.error_message = "Queued backtest is missing its immutable strategy or date range."
            reference.save(update_fields=["status", "error_message", "updated_at"])
            return {"invalid": True, "job_id": reference.job_id, "error": reference.error_message}

        schema_version = configuration.get("strategy_schema_version") or 1
        v3_run_spec = configuration.get("v3_run_spec")
        is_v3 = str(schema_version) == "3" and strategy.get("kind") == "sigmarail.strategy"
        if not is_v3:
            # ADR 0025: schema 2 is retired; a job queued before the submit refused it fails (#1007).
            reference.status = "failed"
            reference.error_message = ("This strategy is in the older format, which can no longer be backtested. "
                                       "Only version 3 strategies run.")
            reference.save(update_fields=["status", "error_message", "updated_at"])
            return {"invalid": True, "job_id": reference.job_id, "error": reference.error_message}
        if not isinstance(v3_run_spec, dict):
            # ADR 0007: a version 3 run states its run spec; never fill one in here.
            reference.status = "failed"
            reference.error_message = "Queued version 3 backtest is missing its run spec."
            reference.save(update_fields=["status", "error_message", "updated_at"])
            return {"invalid": True, "job_id": reference.job_id, "error": reference.error_message}

        strategy_json = json.dumps(strategy, separators=(",", ":"), sort_keys=True)
        evaluation = configuration.get("evaluation")
        if not isinstance(evaluation, dict):
            evaluation = {}
        worker_id = os.environ.get("RUNNER_ID", socket.gethostname())
        now = django_timezone.now()
        reference.status = "running"
        progress = reference.progress if isinstance(reference.progress, dict) else {}
        progress.update({
            "runner_id": worker_id,
            "worker_claimed_at": now.isoformat(),
            "last_heartbeat": now.isoformat(),
            # #861: from the claim, the run is being prepared (staging, then its data capture).
            "stage": "capture",
            "last_log_line": "Preparing the run",
        })
        reference.progress = progress
        reference.save(update_fields=["status", "progress", "updated_at"])
        claimed = {
            "job_id": reference.job_id,
            "ir_id": reference.ir_id,
            "start_date": start_date,
            "end_date": end_date,
            "lean_project": str(configuration.get("lean_project") or "SigmaRailTradingLab"),
            "strategy_content_hash": reference.strategy_content_hash,
            "strategy_schema_version": schema_version,
            "strategy_base64": base64.b64encode(strategy_json.encode("utf-8")).decode("ascii"),
            "evaluation": {
                key: str(value)
                for key, value in evaluation.items()
                if key in {"initial-cash", "benchmark", "run-costs"} and value is not None
            },
            "v3_run_spec": v3_run_spec,
        }
        return claimed


def _run_claimed_job(job: dict[str, Any]) -> dict[str, Any]:
    from apps.sigmarail_bridge.models import WorkspaceBacktestReference
    from sigmarail_studio_mcp.backtest_runner.runner import BacktestRefused, cancel_job, run_job

    job_id = str(job["job_id"])
    extra_env = {
        "SIGMARAIL_STRATEGY_BASE64": job["strategy_base64"],
        "SIGMARAIL_STRATEGY_CONTENT_HASH": job["strategy_content_hash"],
        "SIGMARAIL_STRATEGY_SCHEMA_VERSION": str(job["strategy_schema_version"]),
        **job.get("evaluation", {}),
    }
    if job.get("v3_run_spec") is not None:
        from sigmarail_studio_mcp.backtest_runner.v3 import V3_RUN_SPEC_ENV

        extra_env[V3_RUN_SPEC_ENV] = json.dumps(job["v3_run_spec"], sort_keys=True, separators=(",", ":"))
    run_finished = threading.Event()
    shutdown_watcher = threading.Thread(
        target=_cancel_job_on_shutdown,
        args=(job_id, run_finished, cancel_job),
        name=f"backtest-shutdown-{job_id}",
        daemon=True,
    )
    shutdown_watcher.start()
    try:
        result = run_job(
            job_id=job_id,
            ir_id=str(job["ir_id"]),
            start_date=str(job["start_date"]),
            end_date=str(job["end_date"]),
            extra_env=extra_env,
            detach=False,
            lean_project=str(job["lean_project"]),
        )
        logger.info("job %s finished with status %s", job_id, result.get("status", "unknown"))
        return result
    except Exception as exc:
        logger.exception("job %s failed before the LEAN runner could complete", job_id)
        WorkspaceBacktestReference.objects.filter(job_id=job_id, status="running").update(
            status="failed",
            error_message=(str(exc) if isinstance(exc, BacktestRefused)
                           else f"Backtest worker failed: {type(exc).__name__}: {exc}")[:4000],
            updated_at=datetime.now(timezone.utc),
        )
        return {"job_id": job_id, "status": "failed", "error": str(exc)}
    finally:
        run_finished.set()
        shutdown_watcher.join(timeout=1.0)


def run_worker(*, poll_seconds: float = 5.0, once: bool = False) -> int:
    _django_setup()
    _add_log_file()
    from sigmarail_studio_mcp.backtest_runner.runner import preflight

    _touch_heartbeat()
    checks = preflight()
    logger.info("worker preflight: %s", json.dumps(checks, sort_keys=True, default=str))
    if not checks.get("ready"):
        logger.error("backtest worker prerequisites are not ready")
        return 2

    _touch_heartbeat()
    worker_id = os.environ.get("RUNNER_ID", socket.gethostname())
    try:
        _fail_orphaned_jobs(worker_id, stop_container=_stop_orphan_container, release_slot=_release_orphan_slot,
                            killed_for_memory=_previous_process_killed_for_memory)
    except Exception:
        logger.exception("could not check for jobs a previous worker process left running")
    processed = False
    while not _STOP:
        _touch_heartbeat()
        try:
            logger.debug("checking the PostgreSQL queue for a pending job")
            job = _claim_pending_job()
        except Exception:
            logger.exception("could not inspect or claim the PostgreSQL backtest queue")
            if once:
                return 1
            time.sleep(max(1.0, poll_seconds))
            continue

        if job is None:
            if once:
                return 0
            time.sleep(max(1.0, poll_seconds))
            continue
        if job.get("invalid"):
            logger.error("rejected malformed queued job %s: %s", job.get("job_id"), job.get("error"))
            processed = True
            if once:
                return 1
            continue

        processed = True
        _run_claimed_job(job)
        if once:
            return 0

    return 0 if processed or not once else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Run queued SigmaRail LEAN backtests from the primary checkout.")
    parser.add_argument("--poll-seconds", type=float, default=5.0)
    parser.add_argument("--once", action="store_true", help="claim at most one queued job and exit")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format=_LOG_FORMAT)
    signal.signal(signal.SIGTERM, _signal_stop)
    signal.signal(signal.SIGINT, _signal_stop)
    return run_worker(poll_seconds=args.poll_seconds, once=args.once)


if __name__ == "__main__":
    raise SystemExit(main())
