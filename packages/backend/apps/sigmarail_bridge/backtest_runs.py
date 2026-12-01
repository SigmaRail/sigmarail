"""The workspace's backtest run list (ADR 0029: one service function per operation).

Run rows and metrics come from ClickHouse's run tables; which runs the workspace owns,
and each strategy's title and current revision, come from PostgreSQL, where the
authored strategy is stored.
"""

from __future__ import annotations

from typing import Any

from sigmarail.features.backtest_runs import list_backtest_runs

from . import strategy_store
from .models import WorkspaceBacktestReference, WorkspaceStrategyReference


def _matches(run: dict[str, Any], term: str) -> bool:
    fields = (run.get("run_id"), run.get("ir_id"), run.get("spec_title"), run.get("status"))
    return any(term in str(value or "").casefold() for value in fields)


def list_workspace_backtest_runs(workspace, client, *, search: str | None = None, **filters: Any) -> dict[str, Any]:
    """The workspace's runs, newest first; ``filters`` are those of ``list_backtest_runs``.

    Each run carries ``spec_title``, ``spec_ir_content_hash`` (the strategy's current
    revision) and ``revision_stale`` (the run used an earlier revision).
    """
    references = list(WorkspaceBacktestReference.objects.filter(tenant=workspace))
    by_id: dict[str, WorkspaceBacktestReference] = {}
    for reference in references:
        by_id[reference.job_id] = reference
        if reference.run_id:
            by_id[reference.run_id] = reference

    term = (search or "").strip().casefold()
    limit = filters.pop("limit", 50)
    # A search matches titles, which ClickHouse doesn't hold: fetch the most, then filter.
    out = list_backtest_runs(client, by_id.keys(), limit=500 if term else limit, **filters)

    ir_ids = {str(run.get("ir_id") or "") for run in out["runs"]} - {""}
    strategies = {
        strategy.ir_id: strategy
        for strategy in WorkspaceStrategyReference.objects.filter(tenant=workspace, ir_id__in=ir_ids)
    }

    runs = []
    for run in out["runs"]:
        strategy = strategies.get(str(run.get("ir_id") or ""))
        reference = by_id.get(str(run.get("run_id") or ""))
        current = None
        if strategy is not None and isinstance(strategy.spec, dict):
            current = strategy.content_hash or strategy_store.content_hash(strategy.spec)
        used = (reference.strategy_content_hash if reference is not None else "") or run.get("ir_content_hash") or ""
        runs.append({
            **run,
            "job_id": reference.job_id if reference is not None else run.get("run_id"),
            "spec_title": (strategy.title or strategy.ir_id) if strategy is not None else None,
            "spec_ir_content_hash": current,
            "revision_stale": bool(used and current and used != current),
            "is_shared": False,
        })
    if term:
        runs = [run for run in runs if _matches(run, term)][:limit]
    return {"runs": runs, "total": out["total"] if not term else len(runs), "count": len(runs)}
