"""Completed backtest runs from ``strategy_runs``.

Moved from ``studio/screens/backtest.py`` (ADR 0029). Only the run table is read: jobs,
their status and the strategies they ran belong to the application service, so nothing
here reads ``backtest_jobs`` or a strategy table (neither is defined in this repository).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

_RUN_COLUMNS = """
    run_id, strategy_id, run_timestamp, period_start, period_end, ir_id, ir_schema_version,
    trimRight(CAST(ir_content_hash AS Nullable(String)), '\\0') AS ir_content_hash,
    run_type, trigger, total_return, annual_return, sharpe_ratio, sortino_ratio, max_drawdown,
    win_rate, profit_factor, total_orders, total_fees, start_equity, end_equity, alpha, beta,
    volatility, trimRight(CAST(git_commit AS Nullable(String)), '\\0') AS git_commit, git_branch
"""


def _dates_as_text(row: dict[str, Any]) -> dict[str, Any]:
    for key in ("run_timestamp", "period_start", "period_end"):
        if row.get(key):
            row[key] = str(row[key])
    return row


def unknown_alpha_beta(summary: Any) -> Any:
    """A run's stored metrics with ``alpha`` and ``beta`` unknown (``None``), where it has them.

    What is stored is LEAN's own Alpha and Beta, which read 0 on runs that had a benchmark
    (#1238). The run report's figures are another calculation, made from the recorded sessions
    (``benchmark_statistics``), so the stored ones are never served.
    """
    if not isinstance(summary, dict):
        return summary
    return {key: None if key in ("alpha", "beta") else value for key, value in summary.items()}


def list_backtest_runs(
    client: Any,
    run_ids: Iterable[str] | None = None,
    *,
    strategy_id: str | None = None,
    ir_id: str | None = None,
    ir_content_hash: str | None = None,
    limit: int = 50,
    run_type: str | None = None,
    min_sharpe: float | None = None,
    min_return: float | None = None,
    max_dd: float | None = None,
) -> dict[str, Any]:
    """Completed runs, most recent first; returns ``{"runs", "total"}``.

    ``run_ids``, when given, limits the result to those runs (the caller's visible
    runs); an empty collection returns no runs without a query.
    """
    limit = max(1, min(int(limit), 500))
    run_type = (run_type or "").strip().lower() or None
    ir_id = (ir_id or "").strip() or None
    ir_content_hash = (ir_content_hash or "").strip() or None

    ids = None if run_ids is None else sorted({str(i) for i in run_ids if i})
    if ids is not None and not ids:
        return {"runs": [], "total": 0}

    where: list[str] = []
    params: dict[str, Any] = {}
    if ids is not None:
        where.append("has(%(ids)s, run_id)")
        params["ids"] = ids
    if strategy_id:
        where.append("strategy_id = %(sid)s")
        params["sid"] = strategy_id
    if ir_id:
        where.append("ir_id = %(ir_id)s")
        params["ir_id"] = ir_id
    if ir_content_hash:
        where.append("ir_content_hash = %(ir_content_hash)s")
        params["ir_content_hash"] = ir_content_hash
    if run_type and run_type != "all":
        where.append("run_type = %(rtype)s")
        params["rtype"] = run_type
    if min_sharpe is not None:
        where.append("sharpe_ratio >= %(min_sharpe)s")
        params["min_sharpe"] = float(min_sharpe)
    if min_return is not None:
        where.append("total_return >= %(min_return)s")
        params["min_return"] = float(min_return)
    if max_dd is not None:
        where.append("max_drawdown <= %(max_dd)s")
        params["max_dd"] = float(max_dd)
    where_sql = f"WHERE {' AND '.join(where)}" if where else ""

    counted = client.query(f"SELECT count() AS n FROM strategy_runs FINAL {where_sql}", parameters=params)
    total = int(counted.result_rows[0][0] or 0) if counted.result_rows else 0
    result = client.query(
        f"SELECT {_RUN_COLUMNS} FROM strategy_runs FINAL {where_sql} ORDER BY run_timestamp DESC LIMIT %(limit)s",
        parameters={**params, "limit": limit},
    )
    runs: list[dict[str, Any]] = []
    seen: set[str] = set()
    for values in result.result_rows:
        row = unknown_alpha_beta(dict(zip(result.column_names, values)))
        run_id = str(row.get("run_id") or "")
        if run_id and run_id in seen:
            continue
        seen.add(run_id)
        row.update(status="done", error_message=None, progress_pct=1.0)
        runs.append(_dates_as_text(row))
    return {"runs": runs, "total": total}


__all__ = ["list_backtest_runs", "unknown_alpha_beta"]
