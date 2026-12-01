"""Backtest run listing from ``strategy_runs`` and ``backtest_jobs``.

Moved from ``studio/screens/backtest.py`` (ADR 0029). Only the run tables are read:
strategy titles and revisions belong to the application service, which stores the
authored strategy, so nothing here joins a strategy table.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

ACTIVE_STATUSES = ("pending", "running", "failed")

_RUN_COLUMNS = """
    run_id, strategy_id, run_timestamp, period_start, period_end, ir_id, ir_schema_version,
    trimRight(CAST(ir_content_hash AS Nullable(String)), '\\0') AS ir_content_hash,
    run_type, trigger, total_return, annual_return, sharpe_ratio, sortino_ratio, max_drawdown,
    win_rate, profit_factor, total_orders, total_fees, start_equity, end_equity, alpha, beta,
    volatility, trimRight(CAST(git_commit AS Nullable(String)), '\\0') AS git_commit, git_branch
"""

_JOB_DEFAULTS = {
    "strategy_id": "SigmaRailTradingLab",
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


def _dates_as_text(row: dict[str, Any]) -> dict[str, Any]:
    for key in ("run_timestamp", "period_start", "period_end"):
        if row.get(key):
            row[key] = str(row[key])
    return row


def _rows(result) -> list[dict[str, Any]]:
    return [dict(zip(result.column_names, row)) for row in result.result_rows]


def _count(client: Any, sql: str, params: dict[str, Any]) -> int:
    result = client.query(sql, parameters=params)
    return int(result.result_rows[0][0] or 0) if result.result_rows else 0


def list_backtest_runs(
    client: Any,
    run_ids: Iterable[str] | None = None,
    *,
    strategy_id: str | None = None,
    ir_id: str | None = None,
    ir_content_hash: str | None = None,
    limit: int = 50,
    status: str | None = None,
    run_type: str | None = None,
    min_sharpe: float | None = None,
    min_return: float | None = None,
    max_dd: float | None = None,
    include_jobs: bool = True,
) -> dict[str, Any]:
    """Completed runs and unfinished jobs, most recent first.

    ``run_ids``, when given, limits the result to those run and job IDs (the caller's
    visible runs); an empty collection returns no runs. Returns ``{"runs", "total"}``.
    """
    limit = max(1, min(int(limit), 500))
    status_filter = (status or "").strip().lower() or None
    run_type_filter = (run_type or "").strip().lower() or None
    ir_id = (ir_id or "").strip() or None
    ir_content_hash = (ir_content_hash or "").strip() or None

    ids = None if run_ids is None else sorted({str(i) for i in run_ids if i})
    if ids is not None and not ids:
        return {"runs": [], "total": 0}

    completed: list[dict[str, Any]] = []
    completed_total = 0
    if status_filter not in ACTIVE_STATUSES:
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
        if run_type_filter and run_type_filter != "all":
            where.append("run_type = %(rtype)s")
            params["rtype"] = run_type_filter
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

        completed_total = _count(client, f"SELECT count() AS n FROM strategy_runs FINAL {where_sql}", params)
        result = client.query(
            f"SELECT {_RUN_COLUMNS} FROM strategy_runs FINAL {where_sql} "
            "ORDER BY run_timestamp DESC LIMIT %(limit)s",
            parameters={**params, "limit": limit},
        )
        seen: set[str] = set()
        for row in _rows(result):
            run_id = str(row.get("run_id") or "")
            if run_id and run_id in seen:
                continue
            seen.add(run_id)
            row.update(status="done", error_message=None, progress_pct=1.0)
            completed.append(_dates_as_text(row))

    active: list[dict[str, Any]] = []
    active_total = 0
    if include_jobs and status_filter != "done":
        where = ["status = %(j_status)s"] if status_filter in ACTIVE_STATUSES else ["status != 'done'"]
        params = {"j_status": status_filter} if status_filter in ACTIVE_STATUSES else {}
        if ids is not None:
            where.append("has(%(ids)s, job_id)")
            params["ids"] = ids
        if ir_id:
            where.append("ir_id = %(j_ir_id)s")
            params["j_ir_id"] = ir_id
        where_sql = f"WHERE {' AND '.join(where)}"

        active_total = _count(client, f"SELECT count() AS n FROM backtest_jobs FINAL {where_sql}", params)
        result = client.query(
            "SELECT job_id AS run_id, ir_id, toString(status) AS status, error_message, progress_pct, "
            "submitted_at AS run_timestamp, start_date AS period_start, end_date AS period_end "
            f"FROM backtest_jobs FINAL {where_sql} ORDER BY created_at DESC LIMIT 50",
            parameters=params,
        )
        done_ids = {row["run_id"] for row in completed}
        for row in _rows(result):
            if row["run_id"] in done_ids:
                continue
            active.append(_dates_as_text({**_JOB_DEFAULTS, **row}))

    # Running and pending jobs first, then everything else by recency.
    runs = active + completed
    runs.sort(
        key=lambda r: (
            1 if str(r.get("status") or "").lower() in ("running", "pending") else 0,
            str(r.get("run_timestamp") or ""),
        ),
        reverse=True,
    )
    return {"runs": runs[:limit], "total": completed_total + active_total}


__all__ = ["list_backtest_runs"]
