"""The worker records a refused run in the refusal's own words (issue #1541)."""

import pytest

from apps.sigmarail_bridge.models import WorkspaceBacktestReference
from sigmarail_studio_mcp.backtest_runner import project_registry
from sigmarail_studio_mcp.backtest_runner.worker import _run_claimed_job

pytestmark = pytest.mark.django_db


def test_a_job_without_lean_s_files_fails_with_the_refusal_s_exact_words(user, tenant, tmp_path, monkeypatch):
    monkeypatch.setenv("SIGMARAIL_LEAN_WORKSPACE_ROOT", str(tmp_path))
    project_registry.load_registry.cache_clear()
    (tmp_path / "lean.json").write_text('{"data-folder": "data"}')
    WorkspaceBacktestReference.objects.create(
        tenant=tenant, created_by=user, ir_id="spy", job_id="job-1", run_id="job-1", status="running",
        progress={}, configuration={},
    )

    _run_claimed_job({
        "job_id": "job-1", "ir_id": "spy", "start_date": "2024-12-02", "end_date": "2024-12-05",
        "lean_project": "SigmaRailTradingLab", "strategy_base64": "e30=", "strategy_content_hash": "h",
        "strategy_schema_version": 3, "v3_run_spec": {},
    })

    job = WorkspaceBacktestReference.objects.get(job_id="job-1")
    assert (job.status, job.error_message) == (
        "failed",
        "This backtest didn't start because LEAN's market hours file or symbol file is missing. "
        "Restart the backtest worker, then run the backtest again.",
    )
