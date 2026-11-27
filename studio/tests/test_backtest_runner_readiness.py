from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from sigmarail_studio_mcp.backtest_runner.runner import submit_job


def test_mcp_runner_rejects_missing_authored_pipeline_before_queueing() -> None:
    client = MagicMock()
    with patch(
        "sigmarail_studio_mcp.backtest_runner.ch_client.get_client",
        return_value=client,
    ), patch(
        "screens.backtest_jobs.get_spec_by_ir_id",
        return_value=None,
    ), patch(
        "sigmarail_studio_mcp.backtest_runner.runner._insert_job_state",
    ) as insert_job, pytest.raises(ValueError, match="all five slots"):
        submit_job(
            "legacy-without-authored-pipeline", "2025-01-02", "2025-02-01"
        )

    client.close.assert_called_once()
    insert_job.assert_not_called()
