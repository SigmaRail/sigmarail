"""The backtest report on the real run tables (#1669).

The report's other tests answer its queries from Python. ClickHouse also refuses a query whose
types don't fit the table, which those can't show.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sigmarail.features.backtest_report import _build_backtest_report

SCHEMA = Path(__file__).resolve().parents[1] / "studio/screens/sql/schema"
DATABASE = "report_on_real_tables"
RUN_ID = "00000000-0000-5000-8000-000000001669"


@pytest.mark.integration
def test_a_stored_runs_report_opens_on_the_real_tables(sigmarail_clickhouse_service):
    if sigmarail_clickhouse_service is None:
        pytest.skip("Use --sigmarail-clickhouse")
    from clickhouse_connect import get_client

    address = {"host": "127.0.0.1", "port": int(sigmarail_clickhouse_service["http_port"]),
               "username": "default", "password": ""}
    admin = get_client(**address)
    admin.command(f"CREATE DATABASE {DATABASE}")
    client = get_client(**address, database=DATABASE)
    try:
        for path in sorted(SCHEMA.glob("0[234]-*.sql")):
            for statement in path.read_text(encoding="utf-8").split(";\n"):
                if statement.strip():
                    client.command(statement)
        client.command(
            "INSERT INTO strategy_runs (run_id, strategy_id, run_timestamp, period_start, period_end, total_return)"
            f" VALUES ('{RUN_ID}', 'synthetic', '2025-06-16 00:00:00', '2025-06-02', '2025-06-16', 0.01)")
        client.insert("strategy_run_artifacts",
                      [[RUN_ID, "synthetic", "summary", json.dumps({"statistics": {}})]],
                      column_names=["run_id", "strategy_id", "artifact_type", "artifact_json"])

        report = _build_backtest_report(client, RUN_ID)

        assert "error" not in report, report
        assert report["run_id"] == RUN_ID
    finally:
        client.close()
        admin.command(f"DROP DATABASE {DATABASE}")
        admin.close()
