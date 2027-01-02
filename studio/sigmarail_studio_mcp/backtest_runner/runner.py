"""LEAN backtest subprocess invocation and AppTension job-state management."""

from __future__ import annotations

import base64
from functools import wraps
import hashlib
import json
import logging
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from sigmarail_studio_mcp.backtest_runner.project_registry import (
    default_project_id,
    get_project,
    lean_workspace_root,
    resolve_output_rel,
)
from sigmarail_studio_mcp.backtest_runner.project_staging import stage_lean_project
from sigmarail_studio_mcp.backtest_runner import v3 as v3_jobs
from sigmarail_lab.run_failure import LEAN_FILES_MISSING, LEAN_FILES_MISSING_NEXT

logger = logging.getLogger(__name__)

#: LEAN's own files, in its data folder; the worker's image brings them (#1541).
LEAN_DATA_FILES = (
    "symbol-properties/symbol-properties-database.csv",
    "market-hours/market-hours-database.json",
)


class BacktestRefused(Exception):
    """The run didn't start; the message is what the person reads, stored as it is."""


def _require_lean_data_files(lean_root: Path) -> None:
    if not all((lean_root / "data" / name).is_file() for name in LEAN_DATA_FILES):
        raise BacktestRefused(f"{LEAN_FILES_MISSING} {LEAN_FILES_MISSING_NEXT}")


def _cleanup_lean_config_after_job(func):
    """Remove the per-job config overlay even when setup or execution fails."""

    @wraps(func)
    def wrapped(job_id: str, *args: Any, **kwargs: Any) -> Any:
        try:
            return func(job_id, *args, **kwargs)
        finally:
            overlay = lean_workspace_root() / f".lean-config-{job_id}.json"
            try:
                overlay.unlink(missing_ok=True)
            except OSError:
                logger.exception("Could not remove temporary LEAN config overlay %s", overlay)
                raise

    return wrapped


def _default_image(project: dict[str, Any] | None = None) -> str:
    """Resolve Lean Docker image: ``LEAN_IMAGE`` env wins, else project yaml, else local."""
    env = os.environ.get("LEAN_IMAGE", "").strip()
    if env:
        return env
    if project and project.get("default_image"):
        return str(project["default_image"]).strip()
    return "lean-local:latest"


def _runner_id() -> str:
    return os.environ.get("RUNNER_ID", socket.gethostname())


def _sigmarail_api_url_for_container() -> str | None:
    """Map host ``SIGMARAIL_API_URL`` to a URL reachable from Lean Docker.

    Immediate MCP submits often have no host ``SIGMARAIL_API_URL`` (workerctl does).
    Default to the local query service via ``host.docker.internal``.
    """
    raw = (os.environ.get("SIGMARAIL_API_URL") or "").strip()
    if not raw:
        docker_host = os.environ.get("SIGMARAIL_API_DOCKER_HOST", "host.docker.internal").strip()
        port = int(os.environ.get("SIGMARAIL_API_PORT", "8088").strip() or "8088")
        return f"http://{docker_host}:{port}"
    from urllib.parse import urlparse

    parsed = urlparse(raw if "://" in raw else f"http://{raw}")
    host = (parsed.hostname or "").lower()
    if host in ("localhost", "127.0.0.1", "::1"):
        docker_host = os.environ.get("SIGMARAIL_API_DOCKER_HOST", "host.docker.internal").strip()
        port = parsed.port or int(os.environ.get("SIGMARAIL_API_PORT", "8088").strip())
        scheme = parsed.scheme or "http"
        return f"{scheme}://{docker_host}:{port}".rstrip("/")
    return raw.rstrip("/")


def _clickhouse_host_for_lean_container() -> str:
    """Resolve the Mac host address from this worker for nested LEAN containers.

    The Compose worker has a host-gateway mapping that reaches native ClickHouse.
    LEAN containers are launched by the worker through Docker and get a different
    ``host-gateway`` (usually 172.17.0.1), so passing the hostname would silently
    point them at the wrong bridge. Pin the worker's resolved IPv4 address for the
    child container; allow an explicit override for non-Docker-Desktop setups.
    """
    explicit = (os.environ.get("CLICKHOUSE_DOCKER_HOST") or "").strip()
    if explicit:
        return explicit
    try:
        return socket.gethostbyname("host.docker.internal")
    except OSError:
        return "host.docker.internal"


def _write_lean_clickhouse_config(
    *,
    lean_root: Path,
    project: dict[str, Any],
    job_id: str,
    host: str,
    port: str,
    database: str,
    user: str,
    password: str,
) -> Path:
    """Create a short-lived LEAN config overlay with worker-owned CH settings."""
    source = Path(str(project["lean_config_template"])).expanduser().resolve()
    original = json.loads(source.read_text())
    # Start from SigmaRail's source-controlled, non-secret LEAN configuration.
    safe_keys = (
        "data-folder",
        "data-provider",
        "composite-data-providers",
        "data-channel-provider",
        "data-aggregator",
        "factor-file-provider",
        "map-file-provider",
        "cache-timeout-seconds",
        "initialization-timeout",
        "clickhouse-timeout-seconds",
        "clickhouse-data-mode",
        "clickhouse-materialize",
        "clickhouse-trace",
        "clickhouse-history-pad-days",
        "clickhouse-backtest-start",
        "clickhouse-backtest-end",
    )
    config = {key: original[key] for key in safe_keys if key in original}
    config.update(
        {
            "container-name": _lean_container_name(job_id),
            "clickhouse-host": host,
            "clickhouse-http-port": int(port),
            "clickhouse-database": database,
            "clickhouse-user": user,
            "clickhouse-password": password,
            "environments": {
                "backtesting": (original.get("environments") or {}).get("backtesting", {})
            },
        }
    )
    # LEAN requires this config file's parent to contain the staged project and
    # the local data directory, so keep the ephemeral file at the workspace root.
    path = lean_root / f".lean-config-{job_id}.json"
    path.write_text(json.dumps(config, indent=2) + "\n")
    path.chmod(0o600)
    return path


def _clickhouse_source_name() -> str:
    """Name the ClickHouse database the worker captures Universe rows from (no credentials)."""
    from sigmarail_studio_mcp.backtest_runner.ch_client import _get_settings

    settings = _get_settings()
    return f"clickhouse:{settings['host']}:{settings['port']}/{settings['database']}"


def _lean_container_name(job_id: str) -> str:
    """Stable, job-scoped Docker name so cancellation can stop the real engine."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", str(job_id)):
        raise ValueError("job_id contains unsupported Docker name characters")
    return f"sigmarail-lean-{job_id}"


def _stop_lean_container(job_id: str) -> None:
    """Stop the LEAN engine container owned by a cancelled backtest."""
    import docker
    from docker.errors import NotFound

    client = docker.from_env()
    try:
        try:
            container = client.containers.get(_lean_container_name(job_id))
        except NotFound:
            return
        container.reload()
        if container.status == "running":
            container.stop(timeout=10)
            container.reload()
        if container.status == "running":
            raise RuntimeError(f"LEAN container did not stop for cancelled job {job_id}")
    finally:
        client.close()


def _strategy_algorithm_parameters(extra_env: dict[str, str] | None) -> dict[str, Any]:
    """Read the immutable strategy's runtime knobs for LEAN's GetParameter()."""
    encoded = str((extra_env or {}).get("SIGMARAIL_STRATEGY_BASE64") or "").strip()
    if not encoded:
        return {}
    try:
        strategy = json.loads(base64.b64decode(encoded, validate=True).decode("utf-8"))
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Queued strategy snapshot is not valid base64 JSON") from exc
    params = strategy.get("AlgorithmParameters", {}) if isinstance(strategy, dict) else {}
    if not isinstance(params, dict):
        raise ValueError("Queued strategy AlgorithmParameters must be an object")
    return params


def _can_import_lean(python_exe: str) -> bool:
    """Return True if ``python_exe -c 'import lean'`` succeeds."""
    try:
        result = subprocess.run(
            [python_exe, "-c", "import lean"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def python_for_lean() -> str:
    """Interpreter that can import the QuantConnect ``lean`` package.

    ``lean_backtest_composite.py`` imports ``lean.components...``. Studio / MCP
    venvs often lack that package even when ``lean`` is on PATH. Prefer:

    1. ``SIGMARAIL_BACKTEST_PYTHON`` / ``LEAN_PYTHON``
    2. ``sys.executable`` if it can ``import lean``
    3. ``python`` next to ``shutil.which('lean')`` (pyenv shim layout)
    4. ``sys.executable`` as last resort (will fail clearly in the log)
    """
    for key in ("SIGMARAIL_BACKTEST_PYTHON", "LEAN_PYTHON"):
        candidate = (os.environ.get(key) or "").strip()
        if candidate and Path(candidate).is_file() and _can_import_lean(candidate):
            return candidate

    if _can_import_lean(sys.executable):
        return sys.executable

    lean_cli = shutil.which("lean")
    if lean_cli:
        sibling = Path(lean_cli).resolve().parent / "python"
        if sibling.is_file() and _can_import_lean(str(sibling)):
            return str(sibling)
        # pyenv shims: lean → versions/X.Y.Z/bin/lean; try same version python3
        try:
            real = Path(lean_cli).resolve()
            version_python = real.parent / "python3"
            if version_python.is_file() and _can_import_lean(str(version_python)):
                return str(version_python)
        except OSError:
            pass

    return sys.executable


# Heartbeat written by vera-backtest-worker each poll cycle (idle or busy).
DEFAULT_WORKER_HEARTBEAT = Path("/tmp/vera-backtest-worker.heartbeat")


def worker_heartbeat_path() -> Path:
    raw = (os.environ.get("SIGMARAIL_BACKTEST_WORKER_HEARTBEAT") or "").strip()
    return Path(raw) if raw else DEFAULT_WORKER_HEARTBEAT


def worker_heartbeat_recent(*, within_seconds: int = 120) -> bool:
    """True if the worker touched its heartbeat file recently (daemon alive)."""
    path = worker_heartbeat_path()
    try:
        age = datetime.now().timestamp() - path.stat().st_mtime
    except OSError:
        return False
    return age <= within_seconds


def _merge_extra_env(
    extra_env: dict[str, str] | None,
    *,
    lean_project: str,
) -> dict[str, str]:
    merged = dict(extra_env or {})
    merged.setdefault("lean_project", lean_project)
    return merged


def _uses_postgres_job_control(extra_env: dict[str, str] | None) -> bool:
    return bool(str((extra_env or {}).get("SIGMARAIL_STRATEGY_BASE64") or "").strip())


#: Seconds between progress updates while a version 3 job captures its Universe rows.
CAPTURE_PROGRESS_SECONDS = 10


class CaptureStopped(Exception):
    """The job left ``running`` during its capture, usually because the user cancelled it."""

    def __init__(self, job_id: str, status: str | None):
        self.status = status or "cancelled"
        super().__init__(f"job {job_id} is {status or 'gone'}; capture stopped")


def _v3_capture_progress(job_id: str, extra_env: dict[str, str] | None, started_at: datetime | None = None):
    """Report a version 3 capture's progress on the job record (issue #135), or None.

    The capture runs before LEAN starts and takes minutes, so the heartbeat and the
    ``capture`` stage show that the worker is busy, and ``started_at`` is the capture's
    start. Updates are at most every CAPTURE_PROGRESS_SECONDS, plus the start and end of
    each phase.

    Each update is also the cancellation check (issue #183): the job record accepts it only
    while the job is pending or running. When it is refused and the job is cancelled,
    finished or gone, the reporter raises CaptureStopped, and the capture stops. A refusal
    while the job is still running, or a failure to read its status, is a database hiccup
    and the capture goes on.
    """
    if not _uses_postgres_job_control(extra_env):
        return None
    last = [float("-inf")]

    def report(phase: str, done: int, total: int) -> None:
        now = time.monotonic()
        if 0 < done < total and now - last[0] < CAPTURE_PROGRESS_SECONDS:
            return
        last[0] = now
        accepted = _update_postgres_job(
            job_id, status="running", runner_id=_runner_id(), stage="capture",
            capture_phase=phase, capture_dates_done=done, capture_dates_total=total,
            started_at=started_at, last_heartbeat=datetime.utcnow(),
            last_log_line=_capture_progress_line(phase, done, total),
        )
        if accepted:
            return
        try:
            status = _postgres_job_status(job_id)
        except Exception:
            logger.exception("Could not read the status of job %s during its capture", job_id)
            return
        if status not in {"pending", "running"}:
            raise CaptureStopped(job_id, status)

    return report


def _update_postgres_job(job_id: str, *, status: str, merge_progress: bool = False, **telemetry: Any) -> bool:
    """Update AppTension's authoritative job record for pinned strategy runs.

    Each update replaces the job's ``progress``; with ``merge_progress`` the given keys are
    laid over the stored ones instead, so what the update doesn't restate is kept.

    A run waits minutes to hours on its capture, on Docker and on LEAN between these updates, so
    the database connection is given back after each one (#1254)."""
    try:
        import django
        from django.utils import timezone

        os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
        django.setup()
        from apps.sigmarail_bridge.models import WorkspaceBacktestReference
        from common.database import short_database_use

        progress = {
            key: telemetry[key]
            for key in (
                "progress_pct", "current_sim_date", "elapsed_seconds",
                "estimated_remaining_seconds", "last_heartbeat", "last_log_line",
                "started_at", "completed_at", "lean_output_path", "runner_id",
                "stage", "capture_phase", "capture_dates_done", "capture_dates_total",
                "sessions_done", "sessions_total",
            )
            if key in telemetry and telemetry[key] is not None
        }
        updates: dict[str, Any] = {"status": status}
        updates["updated_at"] = timezone.now()
        if progress:
            updates["progress"] = {key: (value.isoformat() if hasattr(value, "isoformat") else value)
                                    for key, value in progress.items()}
        if telemetry.get("error_message") is not None:
            updates["error_message"] = str(telemetry["error_message"])
        if telemetry.get("result_summary") is not None:
            updates["result_summary"] = telemetry["result_summary"]
        if telemetry.get("run_id") is not None:
            updates["run_id"] = telemetry["run_id"]
        allowed_current_statuses = {
            "pending": ("pending",),
            "running": ("pending", "running"),
            "done": ("running",),
            "failed": ("running",),
            "cancelled": ("pending", "running", "cancelled"),
        }.get(status)
        if not allowed_current_statuses:
            return False
        with short_database_use():
            jobs = WorkspaceBacktestReference.objects.filter(job_id=job_id)
            if merge_progress and "progress" in updates:
                current = jobs.values_list("progress", flat=True).first()
                if isinstance(current, dict):
                    updates["progress"] = {**current, **updates["progress"]}
            updated = jobs.filter(status__in=allowed_current_statuses).update(**updates)
            if updated == 1:
                return True
            # Cancellation is idempotent: the user-facing cancel operation may
            # have committed the terminal state before this runner observes it.
            return status == "cancelled" and jobs.filter(status="cancelled").exists()
    except Exception:
        logger.exception("Could not update AppTension backtest record %s", job_id)
        return False


def _postgres_job_status(job_id: str) -> str | None:
    """Read the authoritative status before starting or finalizing LEAN."""
    import django

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    django.setup()
    from apps.sigmarail_bridge.models import WorkspaceBacktestReference
    from common.database import short_database_use

    with short_database_use():
        return WorkspaceBacktestReference.objects.filter(job_id=job_id).values_list(
            "status", flat=True
        ).first()


# ---------------------------------------------------------------------------
# ClickHouse job-state writes (backtest_jobs table only)
# ---------------------------------------------------------------------------

def _fetch_submitted_at(client: Any, job_id: str) -> datetime | None:
    """Fetch the original submitted_at for a job so state transitions reuse the same ORDER BY key."""
    rows = client.query(
        "SELECT submitted_at FROM backtest_jobs WHERE job_id = %(jid)s LIMIT 1",
        parameters={"jid": job_id},
    )
    if rows.result_rows:
        return rows.result_rows[0][0]
    return None


def _table_has_column(client: Any, column: str) -> bool:
    rows = client.query(
        "SELECT name FROM system.columns"
        " WHERE database = currentDatabase() AND table = 'backtest_jobs' AND name = %(col)s"
        " LIMIT 1",
        parameters={"col": column},
    )
    return bool(rows.result_rows)


_SIM_DATE_RE = re.compile(r"(?:Debug:\s+|Universe\s+)(\d{4}-\d{2}-\d{2})")


def _parse_progress_from_log(
    log_path: Path,
    start_date: str,
    end_date: str,
) -> tuple[float, str | None, str]:
    """Parse latest simulated date and compute progress percentage from lean-backtest.log."""
    if not log_path.is_file():
        return 0.0, None, ""

    try:
        size = log_path.stat().st_size
        offset = max(0, size - 32768)
        with open(log_path, "r", encoding="utf-8", errors="replace") as f:
            if offset > 0:
                f.seek(offset)
            text = f.read()

        lines = [line.strip() for line in text.splitlines() if line.strip()]
        last_line = lines[-1] if lines else ""

        sim_date_str = None
        for line in reversed(lines):
            match = _SIM_DATE_RE.search(line)
            if match:
                sim_date_str = match.group(1)
                break

        if not sim_date_str:
            return 0.0, None, last_line

        d_start = date.fromisoformat(start_date)
        d_end = date.fromisoformat(end_date)
        d_curr = date.fromisoformat(sim_date_str)

        total_days = max(1, (d_end - d_start).days)
        passed_days = max(0, min(total_days, (d_curr - d_start).days))
        progress = round(passed_days / total_days, 4)
        return progress, sim_date_str, last_line
    except Exception:
        return 0.0, None, ""


def _read_sim_progress(output_path: Path) -> dict[str, Any] | None:
    """#861: the session a version 3 run is simulating, from the file its harness rewrites as
    each session is recorded: ``{"sessions_done", "sessions_total", "session"}``. None before
    the first session (LEAN still starting) and for runs whose harness writes none."""
    try:
        data = json.loads((output_path / v3_jobs.PROGRESS_ARTIFACT).read_text(encoding="utf-8"))
        done, total, session = data["sessions_done"], data["sessions_total"], str(data["session"])
        if not (isinstance(done, int) and isinstance(total, int) and total > 0):
            return None
        date.fromisoformat(session)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return {"sessions_done": min(done, total), "sessions_total": total, "session": session}


#: What each capture phase reads, in plain words (#871); see sigmarail.v3_capture.
CAPTURE_PHASE_TEXT = {"members": "Universe rows"}


def _capture_progress_line(phase: str, done: int, total: int) -> str:
    """The status line while a run's data is captured, e.g. "Preparing data: Universe rows, 12 of 42 sessions"."""
    what = CAPTURE_PHASE_TEXT.get(phase, "Universe rows")
    return f"Preparing data: {what}, {done} of {total} sessions"


def _status_line(sim: dict[str, Any] | None, log_line: str, *, writes_progress: bool) -> str:
    """A running job's status line: the session progress for a harness that writes it (from
    "Starting the LEAN engine" until its first session), otherwise LEAN's last log line."""
    if writes_progress or sim is not None:
        return _sim_progress_line(sim)
    return log_line or _sim_progress_line(None)


def _sim_progress_line(progress: dict[str, Any] | None) -> str:
    """The plain status under the bar while LEAN runs; the raw log stays behind Live log (#861)."""
    if progress is None:
        return "Starting the LEAN engine"
    if progress["sessions_done"] >= progress["sessions_total"]:
        # LEAN still writes its results and shuts down after the last session.
        return f"Simulated all {progress['sessions_total']} sessions; LEAN is finishing"
    return (f"Simulating {progress['session']}, session {progress['sessions_done']} "
            f"of {progress['sessions_total']}")


def _insert_job_state(
    client: Any,
    *,
    job_id: str,
    ir_id: str,
    start_date: str,
    end_date: str,
    status: str,
    runner_id: str = "",
    submitted_at: datetime,
    started_at: datetime | None = None,
    completed_at: datetime | None = None,
    lean_output_path: str = "",
    extra_env: str = "",
    error_message: str = "",
    lean_project: str = "",
    progress_pct: float = 0.0,
    current_sim_date: str | date | None = None,
    elapsed_seconds: int = 0,
    estimated_remaining_seconds: int = 0,
    last_heartbeat: datetime | None = None,
    last_log_line: str = "",
) -> None:
    lean_project = lean_project or default_project_id()

    sim_d = None
    if current_sim_date:
        if isinstance(current_sim_date, str):
            try:
                sim_d = date.fromisoformat(current_sim_date)
            except Exception:
                sim_d = None
        elif isinstance(current_sim_date, date):
            sim_d = current_sim_date

    row_dict: dict[str, Any] = {
        "job_id": job_id,
        "ir_id": ir_id,
        "start_date": date.fromisoformat(start_date),
        "end_date": date.fromisoformat(end_date),
        "status": status,
        "runner_id": runner_id,
        "submitted_at": submitted_at,
        "started_at": started_at,
        "completed_at": completed_at,
        "lean_output_path": lean_output_path,
        "extra_env": extra_env,
        "lean_project": lean_project,
        "error_message": error_message,
        "progress_pct": float(progress_pct),
        "current_sim_date": sim_d,
        "elapsed_seconds": int(elapsed_seconds),
        "estimated_remaining_seconds": int(estimated_remaining_seconds),
        "last_heartbeat": last_heartbeat or datetime.utcnow(),
        "last_log_line": str(last_log_line)[:500],
        "created_at": datetime.utcnow(),
    }

    available_cols = set()
    try:
        col_rows = client.query(
            "SELECT name FROM system.columns WHERE database = currentDatabase() AND table = 'backtest_jobs'"
        ).result_rows
        available_cols = {r[0] for r in col_rows}
    except Exception:
        pass

    if available_cols:
        insert_cols = [col for col in row_dict if col in available_cols]
        insert_vals = [row_dict[col] for col in insert_cols]
        client.insert("backtest_jobs", [insert_vals], column_names=insert_cols)
    else:
        base_cols = [
            "job_id", "ir_id", "start_date", "end_date", "status", "runner_id",
            "submitted_at", "started_at", "completed_at", "lean_output_path",
            "extra_env", "error_message", "created_at"
        ]
        base_vals = [row_dict[c] for c in base_cols]
        client.insert("backtest_jobs", [base_vals], column_names=base_cols)



# ---------------------------------------------------------------------------
# Preflight + log tail
# ---------------------------------------------------------------------------

def preflight(*, worker_window_minutes: int = 30) -> dict[str, Any]:
    """Check prerequisites for local lean backtest execution."""
    messages: list[str] = []

    docker_ok = False
    try:
        proc = subprocess.run(
            ["docker", "info"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        docker_ok = proc.returncode == 0
        if not docker_ok:
            detail = (proc.stderr or proc.stdout or "").strip().splitlines()
            messages.append(f"docker: {detail[0] if detail else 'docker info failed'}")
    except FileNotFoundError:
        messages.append("docker: executable not found on PATH")
    except subprocess.TimeoutExpired:
        messages.append("docker: docker info timed out")
    except Exception as exc:
        messages.append(f"docker: {exc}")

    lean_cli_ok = shutil.which("lean") is not None
    if not lean_cli_ok:
        messages.append("lean CLI not found on PATH")

    clickhouse_ok = False
    try:
        from sigmarail_studio_mcp.backtest_runner.ch_client import get_client

        client = get_client()
        try:
            client.query("SELECT 1")
            clickhouse_ok = True
        finally:
            client.close()
    except Exception as exc:
        messages.append(f"clickhouse: {exc}")

    worker_recent = worker_heartbeat_recent(
        within_seconds=max(60, worker_window_minutes * 60)
    )
    if clickhouse_ok and not worker_recent:
        try:
            from sigmarail_studio_mcp.backtest_runner.ch_client import get_client

            client = get_client()
            try:
                rows = client.query(
                    "SELECT count() FROM backtest_jobs"
                    " WHERE runner_id != ''"
                    "   AND started_at >= now() - toIntervalMinute(%(mins)s)",
                    parameters={"mins": worker_window_minutes},
                )
                worker_recent = bool(rows.result_rows and rows.result_rows[0][0] > 0)
            finally:
                client.close()
        except Exception as exc:
            messages.append(f"worker check: {exc}")
    if not worker_recent:
        messages.append(
            f"no worker heartbeat/activity in the last {worker_window_minutes} minutes "
            "(start the SigmaRail backtest-worker service with Docker Compose)"
        )

    ready = docker_ok and lean_cli_ok and clickhouse_ok
    return {
        "docker": docker_ok,
        "lean_cli": lean_cli_ok,
        "clickhouse": clickhouse_ok,
        "worker_recent": worker_recent,
        "ready": ready,
        "messages": messages,
        "lean_python": python_for_lean(),
    }


def tail_log(job_id: str, tail_lines: int = 200) -> dict[str, Any]:
    """Return the last N lines of lean-backtest.log for a job."""
    from sigmarail_studio_mcp.backtest_runner.ch_client import get_client

    tail_lines = max(1, min(int(tail_lines), 5000))
    client = get_client()
    try:
        rows = client.query(
            "SELECT lean_output_path FROM backtest_jobs FINAL"
            " WHERE job_id = %(jid)s LIMIT 1",
            parameters={"jid": job_id},
        )
        if not rows.result_rows or not rows.result_rows[0][0]:
            return {"error": f"job not found or no output path: {job_id}", "lines": []}
        output_path = Path(str(rows.result_rows[0][0]))
    finally:
        client.close()

    log_path = output_path / "lean-backtest.log"
    if not log_path.is_file():
        return {
            "job_id": job_id,
            "log_path": str(log_path),
            "lines": [],
            "error": "log file not found",
        }

    text = log_path.read_text(errors="replace")
    lines = text.splitlines()
    return {
        "job_id": job_id,
        "log_path": str(log_path),
        "lines": lines[-tail_lines:],
    }


# ---------------------------------------------------------------------------
# Legacy post-run: insert results into ClickHouse for non-AppTension jobs.
# ---------------------------------------------------------------------------

def _ir_lineage_from_db(ir_id: str, extra_env: dict[str, str] | None = None) -> tuple[str, str]:
    """Return pinned strategy lineage, falling back to legacy CH for older callers."""
    extra_env = extra_env or {}
    pinned_hash = str(extra_env.get("SIGMARAIL_STRATEGY_CONTENT_HASH") or "").strip()
    pinned_schema = str(extra_env.get("SIGMARAIL_STRATEGY_SCHEMA_VERSION") or "").strip()
    if pinned_hash:
        return pinned_schema, pinned_hash
    from sigmarail_studio_mcp.backtest_runner.ch_client import get_client

    client = get_client()
    try:
        rows = client.query(
            "SELECT spec_schema_version, algorithm_json FROM strategy_algorithm_specs FINAL"
            " WHERE ir_id = %(ir_id)s LIMIT 1",
            parameters={"ir_id": ir_id},
        )
        if not rows.result_rows:
            return "", ""
        ver, algo_json = rows.result_rows[0]
        ver_s = str(ver) if ver is not None else ""
        payload = (algo_json or "").encode("utf-8")
        content_hash = hashlib.sha256(payload).hexdigest() if payload else ""
        return ver_s, content_hash
    finally:
        client.close()


def _engine_git_info(lean_root: Path) -> tuple[str, str]:
    """Return (short_sha, branch) of the LEAN engine repo for run provenance."""
    import subprocess

    for repo in (lean_root.parent / "Lean", lean_root):
        if not (repo / ".git").exists():
            continue
        try:
            sha = subprocess.run(
                ["git", "-C", str(repo), "rev-parse", "--short", "HEAD"],
                capture_output=True, text=True, timeout=10,
            ).stdout.strip()
            branch = subprocess.run(
                ["git", "-C", str(repo), "rev-parse", "--abbrev-ref", "HEAD"],
                capture_output=True, text=True, timeout=10,
            ).stdout.strip()
            if sha:
                return sha, (branch or "local")
        except Exception:
            continue
    # #862: the worker image has no .git; it carries the revision it was built from.
    revision = os.environ.get("SIGMARAIL_BUILD_REVISION", "").strip()
    if revision and revision != "unknown":
        branch = os.environ.get("SIGMARAIL_BUILD_BRANCH", "").strip()
        # An unrecorded branch is said so: an empty one would be stored as "local".
        return revision[:12], (branch if branch and branch != "unknown" else "unknown")
    return "", ""


def _docker_image_info(image: str) -> tuple[str, str]:
    """Return (short_image_id, created) of the docker image used for the run."""
    import subprocess

    if not image:
        return "", ""
    try:
        out = subprocess.run(
            ["docker", "image", "inspect", image,
             "--format", "{{.Id}}|{{.Created}}"],
            capture_output=True, text=True, timeout=15,
        ).stdout.strip()
        if out and "|" in out:
            image_id, created = out.split("|", 1)
            short_id = image_id.replace("sha256:", "")[:12]
            return short_id, created
    except Exception:
        pass
    return "", ""


def _insert_strategy_run(
    *,
    lean_root: Path,
    project: dict[str, Any],
    output_path: Path,
    job_id: str,
    ir_id: str,
    start_date: str,
    end_date: str,
    image: str,
    clickhouse_host: str,
    clickhouse_port: str,
    clickhouse_user: str,
    clickhouse_password: str,
    clickhouse_database: str,
    extra_env: dict[str, str] | None = None,
    v3_sessions_json: Path | None = None,
) -> None:
    """Replicate the 'Record run in ClickHouse' step from backtest.yml."""
    lean_cli_name = str(project.get("lean_cli_name") or project.get("id"))
    insert_script = lean_root / lean_cli_name / "scripts" / "insert_strategy_run.py"
    if not insert_script.exists():
        raise FileNotFoundError(f"insert_strategy_run.py not found: {insert_script}")

    summary_files = sorted(output_path.glob("*-summary.json"))
    if not summary_files:
        raise RuntimeError(f"No *-summary.json found in {output_path}")
    summary_json = str(summary_files[0])

    order_events_files = sorted(output_path.glob("*-order-events.json"))
    order_events_json = str(order_events_files[0]) if order_events_files else ""

    backtest_files = [
        f for f in sorted(output_path.glob("*.json"))
        if not f.name.endswith("-summary.json") and not f.name.endswith("-order-events.json")
    ]
    backtest_json = str(backtest_files[0]) if backtest_files else ""

    env = dict(os.environ)
    env.update(
        {
            "CLICKHOUSE_HOST": clickhouse_host,
            "CLICKHOUSE_PORT": str(clickhouse_port),
            "CLICKHOUSE_USER": clickhouse_user,
            "CLICKHOUSE_PASSWORD": clickhouse_password,
            "CLICKHOUSE_DATABASE": clickhouse_database,
        }
    )
    ir_schema_version, ir_content_hash = _ir_lineage_from_db(ir_id, extra_env)
    repo_name = str(project.get("id") or lean_cli_name)
    commit_sha, git_branch = _engine_git_info(lean_root)
    image_id, image_created = _docker_image_info(image)
    cmd = [
        sys.executable, str(insert_script),
        "--run-id", job_id,
        "--run-type", "base",
        "--summary-json", summary_json,
        "--repo-name", repo_name,
        "--trigger", "mcp",
        "--period-start", start_date,
        "--period-end", end_date,
        "--image", image,
        "--ir-id", ir_id,
        "--source-sha256", str(project.get("source_sha256") or ""),
    ]
    if commit_sha:
        cmd += ["--commit-sha", commit_sha]
    if git_branch:
        cmd += ["--git-branch", git_branch]
    if image_id:
        cmd += ["--image-id", image_id]
    if image_created:
        cmd += ["--image-created", image_created]
    if ir_schema_version:
        cmd += ["--ir-schema-version", ir_schema_version]
    if ir_content_hash:
        cmd += ["--ir-content-hash", ir_content_hash]
    if order_events_json:
        cmd += ["--order-events-json", order_events_json]
    if backtest_json:
        cmd += ["--backtest-json", backtest_json]
    day_snapshots = output_path / "backtest_day_snapshots.json"
    if day_snapshots.is_file():
        cmd += ["--day-snapshots-json", str(day_snapshots)]
    accounting = output_path / "backtest_accounting.json"
    if accounting.is_file():
        cmd += ["--accounting-json", str(accounting)]
    config_json = lean_root / str(project.get("config_json") or f"{lean_cli_name}/config.json")
    if config_json.exists():
        cmd += ["--config-json", str(config_json)]
    if v3_sessions_json is not None:
        if not v3_sessions_json.is_file():
            raise RuntimeError(f"Version 3 run produced no {v3_sessions_json.name}")
        cmd += ["--v3-sessions-json", str(v3_sessions_json)]

    result = subprocess.run(cmd, env=env, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(
            f"insert_strategy_run.py failed (rc={result.returncode}): {result.stderr.strip()}"
        )


def _record_failed_run(
    *,
    lean_root: Path,
    project: dict[str, Any],
    output_path: Path,
    job_id: str,
    start_date: str,
    end_date: str,
    returncode: int,
    error_message: str,
    engine_log: str,
    clickhouse: tuple[str, Any, str, str, str],
    container: dict[str, Any] | None = None,
    v3_sessions_json: Path | None,
) -> str:
    """Record a failed run's evidence (``sigmarail_lab.run_failure``); return the job error.

    Recording never changes the job's outcome: on any problem the original error stands.
    """
    from sigmarail_lab.run_failure import failure_message, recorder_arguments, write_failure_record

    try:
        failure_json, record = write_failure_record(
            output_path, returncode=returncode, error_message=error_message, engine_log=engine_log,
            container=container,
        )
        message = failure_message(record)
        lean_cli_name = str(project.get("lean_cli_name") or project.get("id"))
        insert_script = lean_root / lean_cli_name / "scripts" / "insert_strategy_run.py"
        host, port, user, password, database = clickhouse
        env = {**os.environ, "CLICKHOUSE_HOST": host, "CLICKHOUSE_PORT": str(port),
               "CLICKHOUSE_USER": user, "CLICKHOUSE_PASSWORD": password, "CLICKHOUSE_DATABASE": database}
        cmd = [sys.executable, str(insert_script), *recorder_arguments(
            run_id=job_id, strategy_id=str(project.get("id") or lean_cli_name),
            period_start=start_date, period_end=end_date, failure_json=failure_json,
            output_path=output_path, v3_sessions_json=v3_sessions_json,
        )]
        result = subprocess.run(cmd, env=env, capture_output=True, text=True)
        if result.returncode != 0:
            logger.error("Could not record failed run %s: %s", job_id, result.stderr.strip())
        return message
    except Exception:
        logger.exception("Could not record failed run %s", job_id)
        return error_message


def _read_strategy_run_summary(job_id: str) -> dict[str, int | float | None] | None:
    """Read the compact result metrics written by the LEAN run recorder."""
    from sigmarail_studio_mcp.backtest_runner.ch_client import get_client

    columns = (
        "total_return", "annual_return", "sharpe_ratio", "sortino_ratio",
        "max_drawdown", "win_rate", "profit_factor", "total_orders",
        "total_fees", "start_equity", "end_equity", "alpha", "beta",
        "volatility", "information_ratio",
    )
    client = get_client()
    try:
        result = client.query(
            "SELECT " + ", ".join(columns)
            + " FROM strategy_runs FINAL WHERE run_id = %(run_id)s LIMIT 1",
            parameters={"run_id": job_id},
        )
        if not result.result_rows:
            return None
        row = result.result_rows[0]
        return {
            # The stored alpha and beta are LEAN's own, not the run report's calculation (#1238).
            key: (float(value) if isinstance(value, (float, int)) and key not in ("alpha", "beta") else None)
            for key, value in zip(columns, row)
        }
    finally:
        client.close()


def _read_lean_result_summary(output_path: Path) -> dict[str, int | float | None] | None:
    """Extract compact metrics from LEAN's summary without writing to ClickHouse."""
    summary_files = sorted(output_path.glob("*-summary.json"))
    if not summary_files:
        return None
    try:
        payload = json.loads(summary_files[0].read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Could not read LEAN summary: {exc}") from exc
    statistics = payload.get("statistics")
    if not isinstance(statistics, dict):
        raise RuntimeError("LEAN summary is missing its statistics object")

    def number(key: str) -> float | None:
        raw = statistics.get(key)
        if raw is None:
            return None
        text = str(raw).strip().replace(",", "").replace("$", "")
        is_percent = text.endswith("%")
        if is_percent:
            text = text[:-1].strip()
        try:
            value = float(text)
        except (TypeError, ValueError):
            return None
        return value / 100.0 if is_percent else value

    return {
        "total_return": number("Net Profit"),
        "annual_return": number("Compounding Annual Return"),
        "sharpe_ratio": number("Sharpe Ratio"),
        "sortino_ratio": number("Sortino Ratio"),
        "max_drawdown": number("Drawdown"),
        "win_rate": number("Win Rate"),
        # LEAN's Profit-Loss Ratio is average win / average loss, not the
        # closed-trade profit factor stored by SigmaRail's backtest report.
        "profit_factor": None,
        "total_orders": number("Total Orders"),
        "total_fees": number("Total Fees"),
        "start_equity": number("Start Equity"),
        "end_equity": number("End Equity"),
        # LEAN's Alpha and Beta read 0 on runs that had a benchmark, and are not the
        # run report's calculation (#1238).
        "alpha": None,
        "beta": None,
        "volatility": number("Annual Standard Deviation"),
        "information_ratio": number("Information Ratio"),
    }


def _build_lean_cmd(
    *,
    lean_root: Path,
    project: dict[str, Any],
    output_rel: str,
    image: str,
    start_date: str,
    end_date: str,
    job_id: str,
    ir_id: str,
    extra_docker_config: str,
    container_ch_host: str,
    container_ch_port: str,
    container_ch_user: str,
    container_ch_database: str,
    algorithm_parameters: dict[str, Any] | None = None,
    data_mode: str | None = None,
    extra_env: dict[str, str] | None = None,
    sigmarail_api_url: str | None = None,
) -> list[str]:
    """Build argv for lean_backtest_composite.py (matches smoke_backtest_local.sh)."""
    wrapper = lean_root / str(project["composite_wrapper"])
    lean_config = Path(str(project["lean_config_overlay"])).expanduser().resolve()
    lean_cli_name = str(project.get("lean_cli_name") or project.get("id"))
    if not wrapper.is_file():
        raise FileNotFoundError(f"composite wrapper not found: {wrapper}")
    if not lean_config.is_file():
        raise FileNotFoundError(f"lean config overlay not found: {lean_config}")

    cmd = [
        python_for_lean(), str(wrapper),
        lean_cli_name,
        "--output", output_rel,
        "--image", image,
        "--no-update",
        "--lean-config", str(lean_config),
        "--parameter", "start-date", start_date,
        "--parameter", "end-date", end_date,
        "--parameter", "run-id", job_id,
        "--parameter", "sigmarail-strategy-id", ir_id,
        "--parameter", "clickhouse-host", container_ch_host,
        "--parameter", "clickhouse-http-port", container_ch_port,
        "--parameter", "clickhouse-user", container_ch_user,
        "--parameter", "clickhouse-database", container_ch_database,
        "--parameter", "clickhouse-timeout-seconds", "300",
        "--parameter", "initialization-timeout", "1800",
        "--extra-docker-config", extra_docker_config,
    ]
    # LEAN reads runtime parameters from the CLI's --parameter flags. The
    # staged project config.json is used for lineage/artifact recording and
    # does not populate QCAlgorithm.GetParameter() inside the Docker runner.
    # Forward the immutable strategy snapshot's parameters explicitly.
    for key, value in (algorithm_parameters or {}).items():
        if value is None or str(key) in {
            "start-date", "end-date", "run-id", "sigmarail-strategy-id", "run-costs"
        }:
            continue
        parameter_value = (
            json.dumps(value, sort_keys=True)
            if isinstance(value, (dict, list))
            else str(value)
        )
        cmd.extend(["--parameter", str(key), parameter_value])
    if sigmarail_api_url:
        cmd.extend(["--parameter", "sigmarail-api-url", sigmarail_api_url])
    if data_mode:
        cmd.extend(["--parameter", "clickhouse-data-mode", data_mode])
    env = extra_env or {}
    for key in ("initial-cash", "benchmark", "run-costs"):
        val = env.get(key)
        if val is not None and str(val).strip():
            cmd.extend(["--parameter", key, str(val).strip()])
    return cmd


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def submit_job(
    ir_id: str,
    start_date: str,
    end_date: str,
    job_id: str | None = None,
    extra_env: dict[str, str] | None = None,
    lean_project: str | None = None,
) -> str:
    """Queue a backtest, leaving job state in PostgreSQL for AppTension runs."""
    from sigmarail_studio_mcp.backtest_runner.ch_client import get_client

    lean_project = lean_project or default_project_id()
    lean_project = str(get_project(lean_project)["id"])
    job_id = job_id or str(uuid.uuid4())
    now = datetime.utcnow()
    merged_env = _merge_extra_env(extra_env, lean_project=lean_project)
    if _uses_postgres_job_control(merged_env):
        if not _update_postgres_job(job_id, status="pending", last_heartbeat=now):
            raise RuntimeError(f"PostgreSQL backtest record was not found for job {job_id}")
    else:
        client = get_client()
        try:
            _insert_job_state(
                client,
                job_id=job_id,
                ir_id=ir_id,
                start_date=start_date,
                end_date=end_date,
                status="pending",
                submitted_at=now,
                extra_env=json.dumps(merged_env),
                lean_project=lean_project,
            )
        finally:
            client.close()
    return job_id


@_cleanup_lean_config_after_job
def run_job(
    job_id: str,
    ir_id: str,
    start_date: str,
    end_date: str,
    extra_env: dict[str, str] | None = None,
    detach: bool = True,
    lean_project: str | None = None,
) -> dict[str, Any]:
    """Claim and execute a backtest job via lean backtest subprocess.

    detach=True  — fire and forget (MCP interactive use); returns immediately.
    detach=False — blocking (worker daemon); waits for completion and posts results.
    """
    from sigmarail_studio_mcp.backtest_runner.ch_client import get_client

    lean_project = lean_project or default_project_id()
    if extra_env and extra_env.get("lean_project"):
        lean_project = str(extra_env["lean_project"])
    project = get_project(lean_project)
    lean_project = str(project["id"])

    lean_root = lean_workspace_root()
    _require_lean_data_files(lean_root)
    v3_package: dict[str, Any] | None = None
    v3_answers = None
    capture_started_at: datetime | None = None
    if v3_jobs.is_v3_job(extra_env):
        if detach:
            raise ValueError("Version 3 jobs run only in the blocking backtest worker.")
        # ADR 0014: capture the Universe rows before LEAN starts.
        strategy_document, stated_run_spec = v3_jobs.v3_job_inputs(extra_env or {})
        capture_started_at = datetime.utcnow()
        capture_client = get_client()
        try:
            v3_marker = v3_jobs.data_marker(strategy_document, stated_run_spec, client=capture_client)
            v3_package, v3_capture = v3_jobs.build_v3_run_package(
                strategy_document, stated_run_spec, client=capture_client,
                source=_clickhouse_source_name(),
                progress=_v3_capture_progress(job_id, extra_env, started_at=capture_started_at),
            )
        except CaptureStopped as stopped:
            # Cancelled (or finished elsewhere) while capturing: not a failure, and LEAN never starts.
            logger.info("job %s: %s", job_id, stopped)
            return {"job_id": job_id, "status": stopped.status, "lean_project": lean_project}
        finally:
            capture_client.close()
        try:
            staged, v3_index_hash = v3_jobs.stage_v3_project(
                lean_root, job_id=job_id, ir_id=ir_id, package=v3_package, capture=v3_capture)
        finally:
            v3_jobs.close_v3_capture(v3_capture)
            del v3_capture  # LEAN reads the rows from disk; the worker keeps none (issue #1234)
        v3_answers = v3_jobs.run_answers(staged.root, v3_package, v3_index_hash, get_client, v3_marker)
        # The worker keeps only what it passes on.
        v3_package = {"run_spec": v3_package["run_spec"], "hashes": v3_package["hashes"]}
    else:
        staged = stage_lean_project(
            lean_root,
            job_id=job_id,
            strategy_id=ir_id,
            algorithm_parameters=_strategy_algorithm_parameters(extra_env),
        )
    project = dict(project)
    project["lean_cli_name"] = staged.project_name
    project["config_json"] = str(staged.root / "config.json")
    project["composite_wrapper"] = str(
        staged.root / "scripts" / "lean_backtest_composite.py"
    )
    project["source_sha256"] = staged.source_sha256
    image = _default_image(project)
    runner_id = _runner_id()
    output_rel = resolve_output_rel(lean_project, job_id, root=lean_root)
    output_path = lean_root / output_rel
    output_path.mkdir(parents=True, exist_ok=True)

    container_ch_host = _clickhouse_host_for_lean_container()
    container_ch_port = os.environ.get("CLICKHOUSE_PORT", "8123")
    container_ch_user = os.environ.get("CLICKHOUSE_USER", "testuser")
    container_ch_password = os.environ.get("CLICKHOUSE_PASSWORD", "testanalysis")
    container_ch_database = os.environ.get("CLICKHOUSE_DATABASE", "sigmarail")
    lean_config_path = _write_lean_clickhouse_config(
        lean_root=lean_root,
        project=project,
        job_id=job_id,
        host=container_ch_host,
        port=container_ch_port,
        database=container_ch_database,
        user=container_ch_user,
        password=container_ch_password,
    )
    lean_project_config = dict(project)
    lean_project_config["lean_config_overlay"] = str(lean_config_path)
    if v3_package is not None:
        v3_jobs.configure_v3_lean_config(lean_config_path, v3_package["run_spec"])

    merged_env = _merge_extra_env(extra_env, lean_project=lean_project)
    docker_env: dict[str, str] = {
        "SIGMARAIL_STRATEGY_ID": ir_id,
        "SIGMARAIL_DEPLOYMENT_ID": merged_env.get("deployment-id", ""),
        "CLICKHOUSE_HOST": container_ch_host,
        "CLICKHOUSE_PORT": container_ch_port,
        "CLICKHOUSE_USER": container_ch_user,
        "CLICKHOUSE_PASSWORD": container_ch_password,
        "CLICKHOUSE_DATABASE": container_ch_database,
    }
    query_url = _sigmarail_api_url_for_container()
    if query_url:
        docker_env["SIGMARAIL_API_URL"] = query_url
    query_key = (os.environ.get("SIGMARAIL_API_KEY") or "").strip()
    if query_key:
        docker_env["SIGMARAIL_API_KEY"] = query_key
    docker_env.update({k: v for k, v in merged_env.items() if k != "lean_project"})
    extra_docker_config = json.dumps({"environment": docker_env})

    if v3_package is not None:
        # The run package carries the strategy, params and run spec; the container
        # gets no strategy or credential environment and LEAN only the package identity.
        cmd = v3_jobs.build_v3_lean_cmd(
            python=python_for_lean(),
            wrapper=Path(str(project["composite_wrapper"])),
            project=str(project["lean_cli_name"]),
            output_rel=output_rel,
            image=image,
            lean_config=lean_config_path,
            package_hash=v3_package["hashes"]["package"],
            index_hash=v3_index_hash,
        )
    else:
        cmd = _build_lean_cmd(
            lean_root=lean_root,
            project=lean_project_config,
            output_rel=output_rel,
            image=image,
            start_date=start_date,
            end_date=end_date,
            job_id=job_id,
            ir_id=ir_id,
            extra_docker_config=extra_docker_config,
            container_ch_host=container_ch_host,
            container_ch_port=container_ch_port,
            container_ch_user=container_ch_user,
            container_ch_database=container_ch_database,
            algorithm_parameters=_strategy_algorithm_parameters(merged_env),
            data_mode=merged_env.get("data_mode") or merged_env.get("data-mode") or merged_env.get("clickhouse-data-mode"),
            extra_env=merged_env,
            sigmarail_api_url=query_url,
        )

    log_path = output_path / "lean-backtest.log"
    # A version 3 run started when its capture did (issue #183), so elapsed time includes it.
    started_at = capture_started_at or datetime.utcnow()

    postgres_control = _uses_postgres_job_control(merged_env)
    client = get_client()
    try:
        original_submitted_at = None if postgres_control else _fetch_submitted_at(client, job_id)
        original_submitted_at = original_submitted_at or started_at
        if postgres_control:
            if not _update_postgres_job(
                job_id, status="running", runner_id=runner_id, started_at=started_at,
                lean_output_path=str(output_path), last_heartbeat=started_at, stage="backtest",
                last_log_line=_sim_progress_line(None),
            ):
                raise RuntimeError(f"PostgreSQL backtest record was not found for job {job_id}")
        else:
            _insert_job_state(
                client,
                job_id=job_id,
                ir_id=ir_id,
                start_date=start_date,
                end_date=end_date,
                status="running",
                runner_id=runner_id,
                submitted_at=original_submitted_at,
                started_at=started_at,
                lean_output_path=str(output_path),
                extra_env=json.dumps(merged_env),
                lean_project=lean_project,
            )
    finally:
        client.close()

    if postgres_control:
        current_status = _postgres_job_status(job_id)
        if current_status is None:
            raise RuntimeError(f"PostgreSQL backtest record disappeared for job {job_id}")
        if current_status != "running":
            return {
                "job_id": job_id,
                "status": current_status,
                "lean_project": lean_project,
                "log_path": str(log_path),
                "output_path": str(output_path),
            }

    if detach:
        worker_env = os.environ.copy()
        studio_root = str(Path(__file__).resolve().parents[2])
        backend_root = str(Path(studio_root).parent / "packages" / "backend")
        existing_pythonpath = [part for part in worker_env.get("PYTHONPATH", "").split(os.pathsep) if part]
        worker_env["PYTHONPATH"] = os.pathsep.join(dict.fromkeys([backend_root, studio_root, *existing_pythonpath]))
        worker_env.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
        detach_cmd = [
            sys.executable, "-m", "sigmarail_studio_mcp.backtest_runner.run_and_insert",
            "--job-id", job_id,
            "--ir-id", ir_id,
            "--start-date", start_date,
            "--end-date", end_date,
            "--extra-env", json.dumps(merged_env),
            "--lean-project", lean_project,
        ]
        with open(log_path, "wb") as log_fh:
            proc = subprocess.Popen(
                detach_cmd,
                cwd=str(lean_root),
                stdout=log_fh,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                env=worker_env,
            )
        lean_config_path.unlink(missing_ok=True)
        return {
            "job_id": job_id,
            "status": "running",
            "lean_project": lean_project,
            "pid": proc.pid,
            "log_path": str(log_path),
            "output_path": str(output_path),
        }

    # #197: a live backtest takes the Docker slot so no LEAN or end-to-end test run overlaps it.
    # The image is pulled first, so the slot's start grace covers only starting the container.
    # Pulling and waiting are not run time, so they are left out of elapsed time (#204).
    paused_from = datetime.utcnow()
    if os.environ.get(DOCKER_SLOT_WAIT_ENV):
        _ensure_lean_image(image)
    def report_legacy(line: str) -> None:
        client_w = get_client()
        try:
            _insert_job_state(
                client_w, job_id=job_id, ir_id=ir_id, start_date=start_date, end_date=end_date,
                status="running", runner_id=runner_id, submitted_at=original_submitted_at,
                started_at=started_at, lean_output_path=str(output_path), extra_env=json.dumps(merged_env),
                lean_project=lean_project, last_heartbeat=datetime.utcnow(), last_log_line=line,
            )
        finally:
            client_w.close()

    slot_owner = _take_docker_slot(job_id, postgres_control=postgres_control, runner_id=runner_id,
                                   started_at=started_at, output_path=output_path,
                                   report_legacy=report_legacy)
    if slot_owner is False:
        lean_config_path.unlink(missing_ok=True)
        return {"job_id": job_id, "status": "cancelled", "lean_project": lean_project,
                "log_path": str(log_path), "output_path": str(output_path)}
    paused = datetime.utcnow() - paused_from
    watch = None
    container_exit = None
    try:
        # Inside the try, so a failure to start watching still gives the slot back (#204).
        from sigmarail_lab.container_watch import ContainerWatch

        watch = ContainerWatch(_lean_container_name(job_id)).start()
        if v3_answers is not None:
            v3_answers.start()
        returncode = _run_lean_process(
            cmd, lean_root=lean_root, log_path=log_path, job_id=job_id, ir_id=ir_id,
            start_date=start_date, end_date=end_date, started_at=started_at, output_path=output_path,
            postgres_control=postgres_control, runner_id=runner_id, merged_env=merged_env,
            original_submitted_at=original_submitted_at, lean_project=lean_project, get_client=get_client,
            paused=paused, writes_progress=v3_package is not None,
        )
    finally:
        if v3_answers is not None:
            v3_answers.stop()
        if watch is not None:
            container_exit = watch.result()
        lean_config_path.unlink(missing_ok=True)
        if slot_owner:
            from sigmarail_lab.docker_slot import release

            try:
                release(slot_owner)
            except Exception:
                logger.exception("Could not release the Docker slot held by job %s", job_id)


    completed_at = datetime.utcnow()
    succeeded = returncode == 0

    code_snapshot = output_path / "code"
    if code_snapshot.exists():
        shutil.rmtree(code_snapshot, ignore_errors=True)

    log_text = log_path.read_text(errors="replace") if log_path.exists() else ""
    if "Engine.Main(): Analysis Complete" not in log_text:
        succeeded = False

    is_cancelled = False
    if postgres_control:
        from apps.sigmarail_bridge.models import WorkspaceBacktestReference

        is_cancelled = WorkspaceBacktestReference.objects.filter(job_id=job_id, status="cancelled").exists()
    else:
        client = get_client()
        try:
            status_rows = client.query(
                "SELECT status FROM backtest_jobs FINAL WHERE job_id = %(jid)s LIMIT 1",
                parameters={"jid": job_id},
            ).result_rows
            is_cancelled = bool(status_rows and status_rows[0][0] == "cancelled")
        finally:
            client.close()

    if is_cancelled:
        final_status = "cancelled"
        error_msg = "Cancelled by user"
    else:
        final_status = "done" if succeeded else "failed"
        error_msg = "" if succeeded else f"lean exited rc={returncode}"

    if postgres_control and not is_cancelled:
        # #861: LEAN has exited; the results and the report are written now. The sessions the
        # run simulated stay with the stage, so the bar doesn't fall back while it runs. The
        # update merges, so a run without a progress file keeps its last sessions and percent.
        sim = _read_sim_progress(output_path)
        sim_fields = ({} if sim is None else
                      {"sessions_done": sim["sessions_done"], "sessions_total": sim["sessions_total"],
                       "current_sim_date": sim["session"],
                       "progress_pct": round(sim["sessions_done"] / sim["sessions_total"], 4)})
        _update_postgres_job(job_id, status="running", runner_id=runner_id, started_at=started_at,
                             lean_output_path=str(output_path), last_heartbeat=datetime.utcnow(),
                             stage="report", last_log_line="Building the report", merge_progress=True,
                             **sim_fields)

    result_summary = None
    if succeeded and not is_cancelled:
        try:
            if v3_package is not None and (output_path / v3_jobs.SESSIONS_ARTIFACT).is_file():
                v3_jobs.check_data_unchanged(v3_answers)
                v3_jobs.record_capture_hash(staged.root, output_path / v3_jobs.SESSIONS_ARTIFACT,
                                            v3_answers.index_hash)
            if postgres_control:
                # PostgreSQL owns tenant-scoped job state and the compact
                # summary. ClickHouse remains the analytical store for the
                # LEAN report, order, trade, accounting, and chart artifacts;
                # persist those through SigmaRail's existing recorder so the
                # tenant-checked API/MCP report path can read them.
                result_summary = _read_lean_result_summary(output_path)
                if result_summary is None:
                    raise RuntimeError("LEAN completed without producing a summary JSON")
                _insert_strategy_run(
                    lean_root=lean_root,
                    project=project,
                    output_path=output_path,
                    job_id=job_id,
                    ir_id=ir_id,
                    start_date=start_date,
                    end_date=end_date,
                    image=image,
                    clickhouse_host=container_ch_host,
                    clickhouse_port=container_ch_port,
                    clickhouse_user=container_ch_user,
                    clickhouse_password=container_ch_password,
                    clickhouse_database=container_ch_database,
                    extra_env=merged_env,
                    v3_sessions_json=(
                        output_path / v3_jobs.SESSIONS_ARTIFACT if v3_package is not None else None
                    ),
                )
            else:
                # Retain the ClickHouse recorder for legacy jobs that have no
                # AppTension-owned Postgres control record.
                _insert_strategy_run(
                    lean_root=lean_root,
                    project=project,
                    output_path=output_path,
                    job_id=job_id,
                    ir_id=ir_id,
                    start_date=start_date,
                    end_date=end_date,
                    image=image,
                    clickhouse_host=container_ch_host,
                    clickhouse_port=container_ch_port,
                    clickhouse_user=container_ch_user,
                    clickhouse_password=container_ch_password,
                    clickhouse_database=container_ch_database,
                    extra_env=merged_env,
                )
                try:
                    result_summary = _read_strategy_run_summary(job_id)
                except Exception:
                    logger.exception("Could not read result metrics for backtest %s", job_id)
        except Exception as exc:
            final_status = "failed"
            error_msg = f"Backtest result persistence failed: {exc}"
    elif not is_cancelled:
        # #148: keep what the failed LEAN run left (its runtime errors, log tail, order events
        # and partial v3 sessions) so its report is readable instead of not_found.
        error_msg = _record_failed_run(
            lean_root=lean_root, project=project, output_path=output_path, job_id=job_id,
            start_date=start_date, end_date=end_date, returncode=returncode,
            error_message=error_msg, engine_log=log_text,
            container=container_exit.as_record() if container_exit is not None else None,
            clickhouse=(container_ch_host, container_ch_port, container_ch_user,
                        container_ch_password, container_ch_database),
            v3_sessions_json=(output_path / v3_jobs.SESSIONS_ARTIFACT if v3_package is not None else None),
        )

    elapsed_final = int((completed_at - started_at - paused).total_seconds())
    if postgres_control:
        updated = _update_postgres_job(
            job_id, status=final_status, runner_id=runner_id,
            started_at=started_at, completed_at=completed_at,
            lean_output_path=str(output_path), error_message=error_msg,
            progress_pct=1.0 if final_status == "done" else 0.0,
            elapsed_seconds=elapsed_final, estimated_remaining_seconds=0,
            last_heartbeat=completed_at,
            result_summary=result_summary,
        )
        if not updated:
            persisted_status = _postgres_job_status(job_id)
            if persisted_status not in {"done", "failed", "cancelled"}:
                raise RuntimeError(f"Could not persist final PostgreSQL state for job {job_id}")
            final_status = persisted_status
            if final_status == "cancelled":
                error_msg = "Cancelled by user"
    else:
        client = get_client()
        try:
            _insert_job_state(
                client,
                job_id=job_id,
                ir_id=ir_id,
                start_date=start_date,
                end_date=end_date,
                status=final_status,
                runner_id=runner_id,
                submitted_at=original_submitted_at,
                started_at=started_at,
                completed_at=completed_at,
                lean_output_path=str(output_path),
                extra_env=json.dumps(merged_env),
                error_message=error_msg,
                lean_project=lean_project,
                progress_pct=1.0 if final_status == "done" else 0.0,
                elapsed_seconds=elapsed_final,
                estimated_remaining_seconds=0,
                last_heartbeat=completed_at,
            )
        finally:
            client.close()

    return {
        "job_id": job_id,
        "status": final_status,
        "lean_project": lean_project,
        "returncode": returncode,
        "log_path": str(log_path),
        "output_path": str(output_path),
        "error_message": error_msg,
        "result_summary": result_summary,
    }



#: Seconds a live backtest waits for the Docker slot (#197); unset or 0 means it doesn't take it.
DOCKER_SLOT_WAIT_ENV = "SIGMARAIL_DOCKER_SLOT_WAIT"


def _ensure_lean_image(image: str) -> None:
    """Pull the LEAN image if Docker doesn't have it; a failure is left to the LEAN CLI to report."""
    try:
        import docker
        from docker.errors import ImageNotFound

        client = docker.from_env()
        try:
            try:
                client.images.get(image)
            except ImageNotFound:
                logger.info("Pulling LEAN image %s before taking the Docker slot", image)
                client.images.pull(image)
        finally:
            client.close()
    except Exception:
        logger.warning("Could not check or pull LEAN image %s before the run", image, exc_info=True)


def _clickhouse_job_status(job_id: str) -> str | None:
    """A legacy job's status in ClickHouse ``backtest_jobs``."""
    from sigmarail_studio_mcp.backtest_runner.ch_client import get_client

    client = get_client()
    try:
        rows = client.query("SELECT status FROM backtest_jobs FINAL WHERE job_id = %(jid)s LIMIT 1",
                            parameters={"jid": job_id}).result_rows
    finally:
        client.close()
    return str(rows[0][0]) if rows else None


def _take_docker_slot(
    job_id: str, *, postgres_control: bool, runner_id: str, started_at: datetime, output_path: Path,
    report_legacy: Any = None,
) -> str | None | bool:
    """Take the Docker slot for this job's LEAN container (``sigmarail_lab.docker_slot``).

    While waiting, the job shows stage ``waiting`` and what holds Docker, and its cancellation
    is checked: in PostgreSQL for pinned runs, in ClickHouse ``backtest_jobs`` for legacy runs,
    whose ``report_legacy(line)`` writes the line to their job row (#204).

    Returns the owner to release, None when this worker doesn't use the slot (the test
    stack's worker, whose test run already holds it), or False when the job was cancelled
    while waiting. Raises ``SlotBusy`` when Docker stays busy for the whole wait.
    """
    try:
        wait_seconds = int(os.environ.get(DOCKER_SLOT_WAIT_ENV) or 0)
    except ValueError:
        wait_seconds = 0
    if wait_seconds <= 0:
        return None
    from sigmarail_lab.docker_slot import SlotWaitCancelled, acquire

    owner = f"backtest-{job_id}"

    def on_wait(reason: str, waited: int) -> None:
        logger.info("Backtest %s waits for Docker (%ss): %s", job_id, waited, reason)
        if postgres_control:
            _update_postgres_job(
                job_id, status="running", runner_id=runner_id, started_at=started_at,
                lean_output_path=str(output_path), last_heartbeat=datetime.utcnow(), stage="waiting",
                last_log_line=f"Waiting for Docker: {reason}",
            )
        elif report_legacy is not None:
            try:
                report_legacy(f"Waiting for Docker: {reason}")
            except Exception:
                logger.exception("Could not report the Docker wait of job %s", job_id)

    def cancelled() -> bool:
        if postgres_control:
            return _postgres_job_status(job_id) == "cancelled"
        try:
            return _clickhouse_job_status(job_id) == "cancelled"
        except Exception:
            logger.exception("Could not check whether job %s was cancelled", job_id)
            return False

    try:
        acquire(owner, _lean_container_name(job_id), wait_seconds=wait_seconds, on_wait=on_wait,
                should_stop=cancelled)
    except SlotWaitCancelled:
        return False
    if postgres_control:
        _update_postgres_job(job_id, status="running", runner_id=runner_id, started_at=started_at,
                             lean_output_path=str(output_path), last_heartbeat=datetime.utcnow(),
                             stage="backtest", last_log_line=_sim_progress_line(None))
    return owner


def _run_lean_process(
    cmd: list[str], *, lean_root: Path, log_path: Path, job_id: str, ir_id: str, start_date: str,
    end_date: str, started_at: datetime, output_path: Path, postgres_control: bool, runner_id: str,
    merged_env: dict[str, str], original_submitted_at: datetime, lean_project: str, get_client: Any,
    paused: timedelta = timedelta(0), writes_progress: bool = False,
) -> int:
    """Run LEAN, report progress and stop it on cancellation; return its exit code.

    ``paused`` is time since ``started_at`` that was not run time (pulling the image, waiting
    for the Docker slot); it is left out of elapsed and remaining time. ``writes_progress``:
    the harness writes the session progress file (version 3, #861), and its status line is
    read from that file; any other harness keeps its log line.
    """
    with open(log_path, "wb") as log_fh:
        proc = subprocess.Popen(
            cmd, cwd=str(lean_root), stdout=log_fh, stderr=subprocess.STDOUT,
        )

        stop_telemetry = threading.Event()

        def _telemetry_worker() -> None:
            client_t = get_client()
            try:
                while not stop_telemetry.is_set():
                    time.sleep(2.0)
                    if proc.poll() is not None:
                        break
                    prog, sim_d, last_line = _parse_progress_from_log(log_path, start_date, end_date)
                    sim = _read_sim_progress(output_path)
                    if sim is not None:
                        prog = round(sim["sessions_done"] / sim["sessions_total"], 4)
                        sim_d = sim["session"]
                    last_line = _status_line(sim, last_line, writes_progress=writes_progress)
                    counts = ({} if sim is None else
                              {"sessions_done": sim["sessions_done"], "sessions_total": sim["sessions_total"]})
                    elapsed = int((datetime.utcnow() - started_at - paused).total_seconds())
                    est_rem = max(0, int((elapsed / prog) - elapsed)) if prog > 0.02 else 0

                    cancelled = False
                    try:
                        if postgres_control:
                            from apps.sigmarail_bridge.models import WorkspaceBacktestReference
                            from common.database import short_database_use

                            with short_database_use():
                                cancelled = WorkspaceBacktestReference.objects.filter(
                                    job_id=job_id, status="cancelled"
                                ).exists()
                        else:
                            status_rows = client_t.query(
                                "SELECT status FROM backtest_jobs FINAL WHERE job_id = %(jid)s LIMIT 1",
                                parameters={"jid": job_id},
                            ).result_rows
                            cancelled = bool(status_rows and status_rows[0][0] == "cancelled")
                        if cancelled:
                            _stop_lean_container(job_id)
                            proc.terminate()
                            try:
                                proc.wait(timeout=5)
                            except subprocess.TimeoutExpired:
                                proc.kill()
                            break
                    except Exception:
                        if cancelled:
                            logger.exception(
                                "Could not stop LEAN Docker container for cancelled job %s",
                                job_id,
                            )
                            continue
                        logger.exception("Could not check cancellation status for job %s", job_id)

                    try:
                        if postgres_control:
                            _update_postgres_job(
                                job_id, status="running", runner_id=runner_id,
                                started_at=started_at, lean_output_path=str(output_path),
                                progress_pct=prog, current_sim_date=sim_d,
                                elapsed_seconds=elapsed, estimated_remaining_seconds=est_rem,
                                last_heartbeat=datetime.utcnow(), last_log_line=last_line,
                                stage="backtest", **counts,
                            )
                        else:
                            _insert_job_state(
                                client_t,
                                job_id=job_id,
                                ir_id=ir_id,
                                start_date=start_date,
                                end_date=end_date,
                                status="running",
                                runner_id=runner_id,
                                submitted_at=original_submitted_at,
                                started_at=started_at,
                                lean_output_path=str(output_path),
                                extra_env=json.dumps(merged_env),
                                lean_project=lean_project,
                                progress_pct=prog,
                                current_sim_date=sim_d,
                                elapsed_seconds=elapsed,
                                estimated_remaining_seconds=est_rem,
                                last_heartbeat=datetime.utcnow(),
                                last_log_line=last_line,
                            )
                    except Exception:
                        pass
            finally:
                client_t.close()

        telemetry_thread = threading.Thread(target=_telemetry_worker, daemon=True)
        telemetry_thread.start()

        returncode = proc.wait()
        stop_telemetry.set()
        telemetry_thread.join(timeout=3.0)
    return returncode

def cancel_job(job_id: str) -> dict[str, Any]:
    """Cancel AppTension-owned jobs in PostgreSQL; retain CH for legacy jobs only."""
    try:
        from apps.sigmarail_bridge.models import WorkspaceBacktestReference

        updated = WorkspaceBacktestReference.objects.filter(job_id=job_id).exclude(
            status__in=("done", "failed", "cancelled")
        ).update(status="cancelled", error_message="Cancelled by user")
        if updated:
            return {"job_id": job_id, "status": "cancelled", "cancelled": True}
        if WorkspaceBacktestReference.objects.filter(job_id=job_id).exists():
            return {"job_id": job_id, "status": "already_finished", "cancelled": False}
    except Exception:
        logger.exception("Could not cancel AppTension backtest job %s", job_id)
    from sigmarail_studio_mcp.backtest_runner.ch_client import get_client

    client = get_client()
    try:
        rows = client.query(
            "SELECT ir_id, start_date, end_date, submitted_at, started_at, lean_output_path, extra_env, lean_project"
            " FROM backtest_jobs FINAL WHERE job_id = %(jid)s LIMIT 1",
            parameters={"jid": job_id},
        ).result_rows
        if not rows:
            return {"job_id": job_id, "cancelled": False, "error": "job not found"}

        ir_id, s_date, e_date, sub_at, st_at, out_p, ex_env, l_proj = rows[0]
        _insert_job_state(
            client,
            job_id=job_id,
            ir_id=str(ir_id),
            start_date=str(s_date),
            end_date=str(e_date),
            status="cancelled",
            submitted_at=sub_at,
            started_at=st_at,
            completed_at=datetime.utcnow(),
            lean_output_path=str(out_p or ""),
            extra_env=str(ex_env or ""),
            lean_project=str(l_proj or ""),
            error_message="Cancelled by user",
            progress_pct=0.0,
            estimated_remaining_seconds=0,
        )
    finally:
        client.close()

    return {"job_id": job_id, "status": "cancelled"}


def investigate_job(
    job_id: str,
    *,
    heartbeat_stale_seconds: int = 180,
    log_stale_seconds: int = 600,
    tail_lines: int = 40,
) -> dict[str, Any]:
    """Deep-dive one job: live telemetry + log forensics + hang verdict.

    Verdicts: ``running`` (healthy), ``pending``, ``hung`` (telemetry/log stale
    while status=running), ``orphaned`` (log shows Analysis Complete but status
    still running — worker died mid-run), ``done`` / ``failed`` / ``cancelled``
    with post-run diagnostics (strategy_runs row present? error lines?).
    Includes concrete next-step hints (e.g. cancel + resubmit).
    """
    from sigmarail_studio_mcp.backtest_runner.ch_client import get_client

    job_id = job_id.strip()
    if not job_id:
        return {"error": "job_id is required", "code": "invalid_argument"}
    tail_lines = max(5, min(int(tail_lines), 200))

    client = get_client()
    try:
        rows = client.query(
            """
            SELECT ir_id, status, start_date, end_date, submitted_at, started_at,
                   completed_at, lean_output_path, error_message, progress_pct,
                   current_sim_date, elapsed_seconds, estimated_remaining_seconds,
                   last_heartbeat, last_log_line
            FROM backtest_jobs FINAL WHERE job_id = %(jid)s LIMIT 1
            """,
            parameters={"jid": job_id},
        ).result_rows
        if not rows:
            return {"error": f"job not found: {job_id}", "code": "not_found"}
        (ir_id, status, s_date, e_date, sub_at, st_at, comp_at, out_p,
         err_msg, prog, sim_d, elapsed, est_rem, last_hb, last_line) = rows[0]

        run_rows: list = []
        try:
            run_rows = client.query(
                "SELECT run_id FROM strategy_runs FINAL WHERE run_id = %(jid)s LIMIT 1",
                parameters={"jid": job_id},
            ).result_rows
        except Exception:
            pass
    finally:
        client.close()

    now = datetime.utcnow()
    out: dict[str, Any] = {
        "job_id": job_id,
        "ir_id": str(ir_id),
        "status": str(status),
        "period": f"{s_date}..{e_date}",
        "error_message": str(err_msg or ""),
        "stored_progress_pct": float(prog or 0.0),
        "stored_sim_date": str(sim_d) if sim_d else None,
        "stored_elapsed_seconds": int(elapsed or 0),
        "stored_est_remaining_seconds": int(est_rem or 0),
        "strategy_run_row": bool(run_rows),
    }

    # --- Log forensics -------------------------------------------------------
    log_path = Path(str(out_p or "")) / "lean-backtest.log" if out_p else None
    log_tail: list[str] = []
    analysis_complete = False
    log_age_seconds: int | None = None
    fresh_prog: float | None = None
    fresh_sim: str | None = None
    if log_path is not None and log_path.is_file():
        try:
            mtime = datetime.utcfromtimestamp(log_path.stat().st_mtime)
            log_age_seconds = int((now - mtime).total_seconds())
        except Exception:
            log_age_seconds = None
        try:
            size = log_path.stat().st_size
            with open(log_path, "r", encoding="utf-8", errors="replace") as f:
                if size > 65536:
                    f.seek(size - 65536)
                chunk = f.read()
            lines_all = chunk.splitlines()
            analysis_complete = "Engine.Main(): Analysis Complete" in chunk
            log_tail = [ln for ln in lines_all[-tail_lines:]]
            fresh_prog, fresh_sim, _ = _parse_progress_from_log(
                log_path, str(s_date), str(e_date)
            )
        except Exception:
            pass
    elif log_path is not None:
        log_age_seconds = None

    out["log_path"] = str(log_path) if log_path else ""
    out["log_exists"] = bool(log_path and log_path.is_file())
    out["log_age_seconds"] = log_age_seconds
    out["log_fresh_progress_pct"] = fresh_prog
    out["log_fresh_sim_date"] = fresh_sim
    out["analysis_complete"] = analysis_complete
    out["log_tail"] = log_tail

    heartbeat_age: int | None = None
    if last_hb is not None:
        try:
            hb = last_hb
            if isinstance(hb, str):
                hb = datetime.fromisoformat(hb)
            if hb.tzinfo is not None:
                hb = hb.replace(tzinfo=None)
            heartbeat_age = int((now - hb).total_seconds())
        except Exception:
            heartbeat_age = None
    out["heartbeat_age_seconds"] = heartbeat_age

    # --- Verdict -------------------------------------------------------------
    st = str(status)
    hints: list[str] = []
    if st in ("done", "failed", "cancelled"):
        verdict = st
        if st == "done" and not out["strategy_run_row"]:
            hints.append(
                "status=done but no strategy_runs row for this run_id — check insert_strategy_run "
                "errors in worker logs, or re-run the insert"
            )
        if st == "failed":
            err_lines = [ln for ln in log_tail if "error" in ln.lower() or "exception" in ln.lower()]
            hints.append(
                "inspect log_tail (error lines: %d); typical causes: spec compile error, "
                "missing SIGMARAIL_API_URL, docker image pull" % len(err_lines)
            )
        if st == "cancelled":
            hints.append("resubmit with submit_job when ready")
    elif st == "running":
        if analysis_complete:
            verdict = "orphaned"
            hints.append(
                "log shows 'Analysis Complete' but job never finalized — worker/telemetry died "
                "mid-run; verify the SigmaRail backtest-worker service, then cancel + resubmit"
            )
        elif (heartbeat_age is not None and heartbeat_age > heartbeat_stale_seconds) or (
            log_age_seconds is not None and log_age_seconds > log_stale_seconds
        ):
            verdict = "hung"
            hints.append(
                f"heartbeat_age={heartbeat_age}s log_age={log_age_seconds}s exceed thresholds "
                f"({heartbeat_stale_seconds}s/{log_stale_seconds}s) — engine likely hung; "
                "cancel via cancel_backtest then resubmit"
            )
        else:
            verdict = "running"
            if fresh_prog:
                out["live_progress_pct"] = fresh_prog
                out["live_sim_date"] = fresh_sim
            hints.append("healthy — telemetry fresh; check back again or use wait_for_backtest")
    elif st == "pending":
        verdict = "pending"
        worker_alive = worker_heartbeat_recent()
        out["worker_alive"] = worker_alive
        if not worker_alive:
            hints.append("no recent worker heartbeat — start the SigmaRail backtest-worker service")
        else:
            hints.append("queued — worker will claim when a slot frees")
    else:
        verdict = st or "unknown"

    out["verdict"] = verdict
    out["hints"] = hints
    return out


def _lint_guard(spec_json: str) -> None:
    """Refuse an invalid spec at the only INSERT.

    ``save_spec_guarded`` already lints, but that is a *caller*; this function is the single
    write path to ``strategy_algorithm_specs`` and is reachable directly, so leaving it
    ungated means one door stayed open. Honours ``SIGMARAIL_SPEC_LINT``
    (``off`` | ``warn`` | ``enforce``, default ``enforce``).

    Skipped silently when the linter cannot be imported — this package deliberately does not
    depend on SigmaRail, and the guarded path still enforces. A gate that cannot run must not
    pretend to have run, so the guarded caller reports the skip separately.
    """
    mode = (
        os.environ.get("SIGMARAIL_SPEC_LINT", "enforce")
    ).strip().lower()
    if mode == "off":
        return
    try:
        from sigmarail_spec import strategy_lint as spec_lint
    except Exception:
        return
    try:
        findings = spec_lint.lint_spec_json(
            spec_json,
            runtime_kwargs=spec_lint.resolve_runtime_kwargs(),
        )
    except Exception:
        return
    errors = [f for f in findings if getattr(f, "severity", "") == "error"]
    if errors and mode == "enforce":
        detail = "; ".join(
            f"{f.code} {f.path}: {f.message}" for f in errors[:6]
        )
        raise ValueError(
            f"spec lint rejected the save: {len(errors)} error(s) — {detail}"
        )


def save_spec(
    ir_id: str,
    title: str,
    spec_json: str,
    notes: str = "",
    spec_schema_version: int | None = None,
    portfolio_json: str | None = None,
    compiler_version: str = "",
    pipeline_json: str | None = None,
    parent_ir_id: str | None = None,
    parent_content_hash: str | None = None,
    mutation_type: str = "init",
    changelog_notes: str = "",
    author_agent: str = "user",
    is_ephemeral: int = 0,
) -> dict[str, Any]:
    """INSERT a SigmaRailLab spec into strategy_algorithm_specs.

    ``spec_json`` is the compiled SigmaRailStrategyV1 (run artifact). ``pipeline_json``
    (optional) is the authored PipelineDocument for Studio/agent round-trip.
    ``portfolio_json`` (optional) is the PortfolioDocument source of truth.
    """
    from sigmarail_studio_mcp.backtest_runner.ch_client import get_client

    try:
        doc = json.loads(spec_json)
    except json.JSONDecodeError as exc:
        raise ValueError(f"spec_json is not valid JSON: {exc}") from exc

    _lint_guard(spec_json)

    if spec_schema_version is None:
        raw_ver = doc.get("schema_version")
        try:
            spec_schema_version = int(raw_ver) if raw_ver is not None else 1
        except (TypeError, ValueError):
            spec_schema_version = 1

    content_hash = hashlib.sha256(spec_json.encode("utf-8")).hexdigest()

    client = get_client()
    try:
        cols = [
            "ir_id",
            "spec_schema_version",
            "title",
            "algorithm_json",
            "notes",
        ]
        row: list[Any] = [ir_id, spec_schema_version, title, spec_json, notes]
        if portfolio_json is not None:
            cols.append("portfolio_json")
            row.append(portfolio_json)
        if pipeline_json is not None:
            cols.append("pipeline_json")
            row.append(pipeline_json)
        if compiler_version:
            cols.append("compiler_version")
            row.append(compiler_version)
        if parent_ir_id is not None:
            cols.append("parent_ir_id")
            row.append(parent_ir_id)
        if parent_content_hash is not None:
            cols.append("parent_content_hash")
            row.append(parent_content_hash)
        cols.append("mutation_type")
        row.append(mutation_type or "init")
        if changelog_notes:
            cols.append("changelog_notes")
            row.append(changelog_notes)
        if author_agent:
            cols.append("author_agent")
            row.append(author_agent)
        if is_ephemeral:
            cols.append("is_ephemeral")
            row.append(int(is_ephemeral))
        client.insert(
            "strategy_algorithm_specs",
            [row],
            column_names=cols,
        )
    finally:
        client.close()
    return {
        "ir_id": ir_id,
        "inserted": True,
        "spec_schema_version": spec_schema_version,
        "ir_content_hash": content_hash,
    }
