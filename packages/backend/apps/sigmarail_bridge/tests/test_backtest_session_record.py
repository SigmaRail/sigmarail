"""The session record and order events the MCP reads for a run the tenant owns (#187)."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from apps.sigmarail_bridge.graphql import Query
from apps.sigmarail_bridge.models import WorkspaceBacktestReference

pytestmark = pytest.mark.django_db


class _Client:
    closed = False

    def close(self):
        self.closed = True


def _info(user):
    return SimpleNamespace(context=SimpleNamespace(user=user))


def test_session_record_and_order_events_read_an_owned_run(user, tenant):
    WorkspaceBacktestReference.objects.create(
        tenant=tenant, created_by=user, ir_id="spy-v3", job_id="run-187", run_id="run-187", status="done",
        configuration={"start_date": "2025-01-02", "end_date": "2026-11-10", "strategy_schema_version": 3},
    )
    client = _Client()
    with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=tenant), \
            patch("apps.sigmarail_bridge.graphql._clickhouse_client", return_value=client), \
            patch("sigmarail.features.backtest_report.get_backtest_session_record",
                  return_value={"run_id": "run-187", "from": "2025-01-02"}) as record, \
            patch("sigmarail.features.backtest_report.get_backtest_order_events",
                  return_value={"run_id": "run-187", "count": 3}) as events:
        sessions = Query.resolve_sigmarail_backtest_session_record(
            None, _info(user), "run-187", "tenant", from_session="2025-01-02", limit=10)
        orders = Query.resolve_sigmarail_backtest_order_events(None, _info(user), "run-187", "tenant")

    assert sessions == {"run_id": "run-187", "from": "2025-01-02"}
    assert record.call_args.args[1:] == ("run-187", "2025-01-02", None, 10)
    assert orders["count"] == 3 and events.call_args.args[1] == "run-187"
    assert client.closed


def test_a_run_the_tenant_does_not_own_is_not_found(user, tenant):
    with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=tenant), \
            patch("apps.sigmarail_bridge.graphql._clickhouse_client") as connect:
        sessions = Query.resolve_sigmarail_backtest_session_record(None, _info(user), "someone-elses", "tenant")
        orders = Query.resolve_sigmarail_backtest_order_events(None, _info(user), "someone-elses", "tenant")

    assert sessions["code"] == orders["code"] == "not_found"
    connect.assert_not_called()
