"""The promotion gate and paper deployment registration for version 3 strategies (#616).

ADR 0026 and strategy-editing.md section 4.4: a deployment runs the exact document its
approval run used, stored in PostgreSQL on the run's ``WorkspaceBacktestReference``. So the
gate checks that run, not the strategy's current revision, which may have changed since.
Version 3 strategies have no row in ClickHouse's ``strategy_algorithm_specs``; Studio's
schema 2 gate (``screens.live_promotion.check_promotion_gate``) reads that table and stays
the path for every other strategy (ADR 0029: one service function per operation).

PostgreSQL holds the run's job status and its stored copy and hash. ClickHouse's
``strategy_runs`` holds the hash the runner recorded for the completed run and its metrics.

A version 3 deployment's record is ``WorkspaceDeploymentReference`` alone (ADR 0100 rule 1):
registering one writes nothing to ClickHouse, and starting it is a request the paper runner
acts on (``deployments.request_deployment_action``). Studio's ``live_deployments`` registry
stays for schema 2 strategies.
"""

from __future__ import annotations

import logging
from typing import Any

from django.http import JsonResponse

from . import promotion_records
from .in_process_api import InProcessResponse
from .models import WorkspaceBacktestReference, WorkspaceStrategyReference

logger = logging.getLogger(__name__)

_RUN_COLUMNS = (
    "SELECT run_id, ir_id, trimRight(CAST(ir_content_hash AS Nullable(String)), '\\0') AS ir_content_hash,"
    "       total_return, annual_return, sharpe_ratio, max_drawdown,"
    "       period_start, period_end, run_timestamp"
    " FROM strategy_runs FINAL WHERE run_id = %(run_id)s LIMIT 1"
)


#: The ``schedule.decide`` values live paper trading runs (ADR 0096 rule 7). Live at the close
#: waits for its own issue (#819); every other value is refused before anything is registered.
LIVE_DECIDE = frozenset({"before_open"})

#: The refusals of ADR 0037 rule 3's checks (``promotion_records``): the run isn't approved.
PROMOTION_CODES = frozenset({"not_promoted", "risk_sign_off_missing", "risk_sign_off_withdrawn",
                             "validator_rejected", "validator_accept_missing", "costs_not_stated"})


def _denied(code: str, error: str, **extra: Any) -> dict[str, Any]:
    """A refusal. ``checks`` is empty unless the approval checks were reached (ADR 0103 rule 3)."""
    return {"ok": False, "code": code, "error": error, "checks": [], **extra}


def _clickhouse_client():
    # The same client Studio's gate uses; the gate only reads ``strategy_runs``.
    from screens.ch import get_ch_client

    return get_ch_client()


def _backtest_report(client: Any, run_id: str) -> dict[str, Any]:
    from sigmarail.features.backtest_report import get_backtest_report

    return get_backtest_report(client, run_id)




def check_v3_promotion_gate(
    client: Any,
    *,
    strategy: WorkspaceStrategyReference,
    run: WorkspaceBacktestReference,
    mode: str,
) -> dict[str, Any]:
    """Whether ``run`` may approve a ``mode`` start of ``strategy``; same result shape as Studio's gate.

    ``mode`` is ``promotion_records.PAPER`` or ``LIVE``. A live start needs Risk's sign-off too
    (ADR 0149). Every deployment today is paper: nothing calls this with ``LIVE`` until live
    trading has its own record (ADR 0100 rule 5).

    The run must belong to the strategy, its job must be done, and the hash the runner recorded
    in ``strategy_runs`` must equal the hash of the copy stored with the run, which is the
    document a deployment runs. The strategy's current revision is not compared. Then the run's
    approvals must pass ADR 0037 rule 3 (``promotion_records``), read from the #904 stores.
    Once the run-integrity checks pass, ``checks`` answers every approval area in order, and
    ``code`` is the first failing one's (ADR 0103 rule 3); while one of them fails it is empty.
    """
    run_id = (run.run_id or run.job_id or "").strip()
    ir_id = strategy.ir_id
    if run.ir_id != ir_id:
        return _denied("ir_mismatch", f"run ir_id {run.ir_id!r} does not match requested {ir_id!r}")
    if run.status != "done":
        return _denied("job_not_done", f"backtest job status is {run.status!r}; must be 'done'",
                       job_status=run.status)
    stored_hash = (run.strategy_content_hash or "").strip()
    if not stored_hash or not isinstance(run.strategy_snapshot, dict):
        return _denied("approval_run_without_snapshot", "the approval run has no stored copy of its strategy")
    decide = str((run.strategy_snapshot.get("schedule") or {}).get("decide") or "")
    if decide not in LIVE_DECIDE:
        return _denied("live_schedule_not_built",
                       f"live trading runs only Trade at the open; this strategy decides {decide or 'at no set time'}, "
                       "and live trading at the close is not built yet (ADR 0096 rule 7). Backtests of it run now.",
                       decide=decide)

    rows = client.query(_RUN_COLUMNS, parameters={"run_id": run_id})
    if not rows.result_rows:
        return _denied("not_found", f"backtest run not found: {run_id}")
    row = dict(zip(rows.column_names, rows.result_rows[0]))
    if str(row.get("ir_id") or "").strip() != ir_id:
        return _denied("ir_mismatch", f"run ir_id {row.get('ir_id')!r} does not match requested {ir_id!r}")
    run_hash = str(row.get("ir_content_hash") or "").strip()
    if not run_hash:
        return _denied("run_strategy_hash_missing",
                       "backtest run has no strategy content hash; rerun the backtest before promotion")
    if run_hash != stored_hash:
        return _denied("run_snapshot_mismatch",
                       "the backtest's recorded strategy hash differs from the copy stored with the run; "
                       "rerun the backtest before promotion")

    # Every approval area is answered; the first failure is the gate's code (ADR 0103 rule 3).
    record = promotion_records.load(run)
    checks = promotion_records.checks(record, mode)
    refused = promotion_records.refusal(record, mode)
    if refused is not None:
        return _denied(*refused, checks=checks, message=promotion_records.refusal_sentence(record, mode))

    report = _backtest_report(client, run_id)
    report = report if isinstance(report, dict) else {}
    return {
        "ok": True,
        "run_id": run_id,
        "ir_id": ir_id,
        "ir_content_hash": run_hash,
        "run_summary": {
            key: row.get(key)
            for key in ("period_start", "period_end", "run_timestamp", "total_return",
                        "annual_return", "sharpe_ratio", "max_drawdown")
        },
        "metrics": report.get("metrics"),
        "highlights": report.get("highlights") or [],
        # Studio's lineage warnings read the schema 2 spec stamp; a version 3 run has none.
        "warnings": [],
        "checks": checks,
    }


def _gate_status(code: str) -> int:
    if code == "not_found":
        return 404
    if code in {"job_not_done", "ir_mismatch", "approval_run_without_snapshot"}:
        return 409
    if code in PROMOTION_CODES:
        return 403
    return 400


def _response(payload: dict[str, Any], status: int) -> InProcessResponse:
    return InProcessResponse(JsonResponse(payload, status=status))


def promotion_gate_response(strategy: WorkspaceStrategyReference, run: WorkspaceBacktestReference) -> InProcessResponse:
    """``GET live/promotion-gate`` for a version 3 strategy, answered by the bridge."""
    try:
        client = _clickhouse_client()
    except Exception as exc:  # noqa: BLE001 - an unreachable warehouse is unavailable, not a refusal
        logger.exception("ClickHouse client unavailable for the promotion gate")
        return _response({"detail": f"ClickHouse unavailable: {exc}"}, 503)
    try:
        gate = check_v3_promotion_gate(client, strategy=strategy, run=run, mode=promotion_records.PAPER)
    except Exception as exc:  # noqa: BLE001 - a warehouse failure must not read as a refusal
        logger.exception("Promotion gate failed")
        return _response({"detail": f"ClickHouse error: {exc}"}, 502)
    finally:
        client.close()
    if not gate.get("ok"):
        gate = {**gate, "message": gate_message(gate)}
    return _response(gate, 200 if gate.get("ok") else _gate_status(str(gate.get("code"))))


def gate_message(gate: dict[str, Any]) -> str:
    """The plain sentence GraphQL gives the same refusal (#896 review, point 4): the approval
    checks' own, which names a run made before its version's sign-off (ADR 0103 rule 4), or the
    code's."""
    from .deployments import refusal_message  # deployments imports this module

    return gate.get("message") or refusal_message(str(gate.get("code")))


def register_deployment_response(
    strategy: WorkspaceStrategyReference,
    run: WorkspaceBacktestReference,
    *,
    deployment_id: str,
) -> InProcessResponse:
    """``POST live/deployments`` for a version 3 strategy: gate the approval run, then register.

    The view has already created the PostgreSQL record; on a refusal it deletes it. Nothing is
    written to ClickHouse, and nothing starts: the status is ``registered`` until a start request.
    """
    try:
        client = _clickhouse_client()
    except Exception as exc:  # noqa: BLE001 - an unreachable warehouse is unavailable, not a refusal
        logger.exception("ClickHouse client unavailable for the promotion gate")
        return _response({"detail": f"ClickHouse unavailable: {exc}"}, 503)
    try:
        gate = check_v3_promotion_gate(client, strategy=strategy, run=run, mode=promotion_records.PAPER)
        if not gate.get("ok"):
            code = str(gate.get("code"))
            return _response({"detail": f"{code}: {gate.get('error')}", "code": code, "message": gate_message(gate),
                              "checks": gate.get("checks") or []}, _gate_status(code))
    except Exception as exc:  # noqa: BLE001 - a warehouse failure must not read as a refusal
        logger.exception("Promotion gate failed")
        return _response({"detail": f"ClickHouse error: {exc}"}, 502)
    finally:
        client.close()
    return _response({
        "deployment_id": deployment_id,
        "ir_id": strategy.ir_id,
        "approval_backtest_run_id": gate["run_id"],
        "status": "registered",
        "promotion_gate": gate,
    }, 201)
