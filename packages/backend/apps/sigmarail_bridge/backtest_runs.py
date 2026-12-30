"""The workspace's backtest run list (ADR 0029: one service function per operation).

PostgreSQL holds which runs the workspace owns, each job's status, and each strategy's
title and current revision. ClickHouse's ``strategy_runs`` holds the completed runs'
metrics. No other ClickHouse table is read.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sigmarail.features.backtest_runs import list_backtest_runs
from sigmarail_lab.run_failure import failure_reason

from . import strategy_store
from .deployments import Reads
from .models import WorkspaceBacktestReference, WorkspaceStrategyReference

#: Job statuses listed as unfinished jobs; a status filter of one of these lists no completed runs.
UNFINISHED = ("pending", "running", "failed", "cancelled")

_NO_METRICS = {
    "strategy_id": None,
    "run_type": "base",
    "trigger": "job",
    "total_return": None,
    "annual_return": None,
    "sharpe_ratio": None,
    "sortino_ratio": None,
    "max_drawdown": None,
    "win_rate": None,
    "profit_factor": None,
    "total_orders": 0,
    "total_fees": 0.0,
    "git_commit": "",
    "git_branch": "",
}


def run_schedule(snapshot: object) -> dict | None:
    """The schedule of the document a run used, with its title (ADR 0096: run views show it).

    ``None`` when the run stored no version 3 document. The title comes from the Spec, so an
    unknown value is shown as stored, with no title.
    """
    from sigmarail_spec.document import DECIDE_VALUES

    schedule = snapshot.get("schedule") if isinstance(snapshot, dict) else None
    if not isinstance(schedule, dict) or not schedule.get("decide"):
        return None
    decide = str(schedule["decide"])
    return {**schedule, "title": DECIDE_VALUES.get(decide, {}).get("title")}


#: A run's phase by its job status or, while it runs, by the stage the worker records (#861).
PHASE_TITLES = {
    "queued": "Queued",
    "waiting": "Waiting for its turn",
    "preparing": "Preparing data",
    "simulating": "Simulating",
    "reporting": "Building the report",
    "done": "Done",
    "failed": "Failed",
    "cancelled": "Cancelled",
}
_STAGE_PHASES = {"waiting": "waiting", "capture": "preparing", "backtest": "simulating", "report": "reporting"}


def run_phase(status: object, progress: object) -> dict[str, str] | None:
    """{code, title} of where a run is (#861), or ``None`` for a status this doesn't know."""
    status = str(status or "").strip().lower()
    stage = str(progress.get("stage") or "") if isinstance(progress, dict) else ""
    if status == "pending":
        code = "queued"
    elif status == "running":
        code = _STAGE_PHASES.get(stage, "simulating")
    elif status in PHASE_TITLES:
        code = status
    else:
        return None
    return {"code": code, "title": PHASE_TITLES[code]}


def run_sessions(progress: object) -> dict[str, Any] | None:
    """Trading sessions simulated out of the run's total, and the session being simulated (#861).

    ``None`` until the worker records both counts."""
    if not isinstance(progress, dict):
        return None
    done, total = progress.get("sessions_done"), progress.get("sessions_total")
    if not isinstance(done, int) or not isinstance(total, int) or isinstance(done, bool) or total <= 0:
        return None
    date = progress.get("current_sim_date")
    return {"done": done, "total": total, "date": str(date)[:10] if date else None}


def job_fields(reference: WorkspaceBacktestReference, reads: Reads) -> dict[str, Any]:
    """What every list of backtest jobs serves of one job: the one place its row is built.

    ``strategy_title`` is the deployment's (``Reads.strategy_title``): ``None`` when this user
    can't use the strategy, or it is gone or untitled. A period date the job didn't record is
    ``None``. Pass one :class:`Reads` for a list, so a strategy is read once however many of its
    jobs are listed."""
    configuration = reference.configuration if isinstance(reference.configuration, dict) else {}

    def when(value):
        return value.isoformat() if value else None

    return {
        "job_id": reference.job_id,
        "run_id": reference.run_id or reference.job_id,
        "ir_id": reference.ir_id,
        "strategy_title": reads.strategy_title(reference.ir_id),
        "status": reference.status,
        "start_date": configuration.get("start_date") or None,
        "end_date": configuration.get("end_date") or None,
        "created_at": when(reference.created_at),
        "updated_at": when(reference.updated_at),
        "progress": reference.progress if isinstance(reference.progress, dict) else {},
        "error_message": reference.error_message,
        "failure": failure_reason(reference.status, reference.error_message),
        "schedule": run_schedule(reference.strategy_snapshot),
    }


def instant(text: Any) -> datetime | None:
    """A timestamp as an instant. One written without a zone is UTC, as the worker writes them."""
    try:
        value = datetime.fromisoformat(str(text or "").strip().replace(" ", "T").replace("Z", "+00:00"))
    except ValueError:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def finished_since(jobs, since: datetime) -> int:
    """How many of ``jobs`` are done and completed at or after ``since``, over every job and not
    one page of them. A job's completion time is the worker's ``completed_at``; a done job that
    recorded none is not counted. A job is last written when it completes or later, so only the
    jobs written since then are read."""
    done = jobs.filter(status="done", updated_at__gte=since).values_list("progress", flat=True)
    completed = (instant(progress.get("completed_at")) for progress in done if isinstance(progress, dict))
    return sum(1 for at in completed if at is not None and at >= since)


def _job_row(reference: WorkspaceBacktestReference, reads: Reads) -> dict[str, Any]:
    """A job as a row of the run list: its fields under the names a completed run uses."""
    job = job_fields(reference, reads)
    return {
        **_NO_METRICS,
        "run_id": job["run_id"],
        "ir_id": job["ir_id"],
        "strategy_title": job["strategy_title"],
        "status": job["status"],
        "error_message": job["error_message"] or None,
        "failure": job["failure"],
        "progress_pct": job["progress"].get("progress_pct"),
        "run_timestamp": job["created_at"],
        "period_start": job["start_date"],
        "period_end": job["end_date"],
    }


def _where(reference: WorkspaceBacktestReference | None, run: dict[str, Any]) -> dict[str, Any]:
    """A run's ``phase`` and ``sessions`` (#861), from its job record when there is one."""
    progress = reference.progress if reference is not None else None
    status = reference.status if reference is not None else run.get("status")
    return {"phase": run_phase(status, progress), "sessions": run_sessions(progress)}


def run_time(value: Any) -> float:
    """A run's ``run_timestamp`` as seconds since the epoch, for ordering (#607).

    Job rows carry an ISO time with a zone ("2026-12-07T17:04:00+00:00"); finished rows carry
    ClickHouse's "2026-12-07 21:19:00", which is UTC with no zone. Text order interleaves the
    two, so both are parsed, a time with no zone read as UTC. A missing or unreadable time sorts
    oldest.
    """
    if isinstance(value, datetime):
        moment = value
    else:
        text = str(value or "").strip()
        if not text:
            return float("-inf")
        try:
            moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return float("-inf")
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.timestamp()


def _matches(run: dict[str, Any], term: str) -> bool:
    fields = (run.get("run_id"), run.get("ir_id"), run.get("spec_title"), run.get("status"))
    return any(term in str(value or "").casefold() for value in fields)


def list_workspace_backtest_runs(
    workspace,
    client,
    *,
    user,
    status: str | None = None,
    include_jobs: bool = True,
    search: str | None = None,
    limit: int = 50,
    **filters: Any,
) -> dict[str, Any]:
    """The workspace's runs: unfinished jobs first, then completed runs, newest first.

    ``user`` is who reads the list: a job row's ``strategy_title`` is served by the rule of
    :func:`job_fields`.

    ``filters`` are those of ``sigmarail.features.backtest_runs.list_backtest_runs``.
    Each run carries ``spec_title``, ``spec_ir_content_hash`` (the strategy's current
    revision) and ``revision_stale`` (the run used an earlier revision).
    """
    status = (status or "").strip().lower() or None
    term = (search or "").strip().casefold()
    references = list(WorkspaceBacktestReference.objects.filter(tenant=workspace))
    by_id: dict[str, WorkspaceBacktestReference] = {}
    for reference in references:
        by_id[reference.job_id] = reference
        if reference.run_id:
            by_id[reference.run_id] = reference

    completed: dict[str, Any] = {"runs": [], "total": 0}
    if status not in UNFINISHED:
        # A search matches titles, which ClickHouse doesn't hold: fetch the most, then filter.
        completed = list_backtest_runs(client, by_id.keys(), limit=500 if term else limit, **filters)
    done_ids = {str(run.get("run_id") or "") for run in completed["runs"]}

    jobs: list[dict[str, Any]] = []
    if include_jobs and status != "done":
        ir_id = (filters.get("ir_id") or "").strip()
        reads = Reads(workspace, user)
        for reference in references:
            if reference.status == "done" or (status and reference.status != status):
                continue
            if ir_id and reference.ir_id != ir_id:
                continue
            if (reference.run_id or reference.job_id) in done_ids:
                continue
            jobs.append(_job_row(reference, reads))

    runs = jobs + completed["runs"]
    ir_ids = {str(run.get("ir_id") or "") for run in runs} - {""}
    strategies = {
        strategy.ir_id: strategy
        for strategy in WorkspaceStrategyReference.objects.filter(tenant=workspace, ir_id__in=ir_ids)
    }
    # ADR 0026 rule 7: a completed run's version, by its first save; a job row serves no hash.
    saved = strategy_store.first_saved(
        (strategies.get(str(run.get("ir_id") or "")), str(run.get("ir_content_hash") or ""))
        for run in completed["runs"])
    enriched = []
    for run in runs:
        strategy = strategies.get(str(run.get("ir_id") or ""))
        reference = by_id.get(str(run.get("run_id") or ""))
        current = None
        if strategy is not None and isinstance(strategy.spec, dict):
            current = strategy.content_hash or strategy_store.content_hash(strategy.spec)
        used = (reference.strategy_content_hash if reference is not None else "") or run.get("ir_content_hash") or ""
        if "ir_content_hash" in run:
            run = {**run, "ir_content_saved_at": saved.get(
                (strategy.pk, run["ir_content_hash"])) if strategy is not None else None}
        enriched.append({
            **run,
            "job_id": reference.job_id if reference is not None else run.get("run_id"),
            "spec_title": (strategy.title or strategy.ir_id) if strategy is not None else None,
            "spec_ir_content_hash": current,
            "revision_stale": bool(used and current and used != current),
            "is_shared": False,
            "schedule": run_schedule(reference.strategy_snapshot if reference is not None else None),
            **_where(reference, run),
        })
    if term:
        enriched = [run for run in enriched if _matches(run, term)]

    # Running and pending jobs first, then everything else by recency.
    enriched.sort(
        key=lambda r: (str(r.get("status") or "") in ("running", "pending"), run_time(r.get("run_timestamp"))),
        reverse=True,
    )
    total = len(enriched) if term else completed["total"] + len(jobs)
    return {"runs": enriched[:limit], "total": total, "count": len(enriched[:limit])}
