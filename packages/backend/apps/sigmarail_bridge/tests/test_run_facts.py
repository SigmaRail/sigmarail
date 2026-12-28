"""runFacts and order events for a run the tenant owns (ADR 0061 rule 4, #187, #329)."""

import json
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from graphql import build_schema
from graphql_relay import to_global_id
from rest_framework.test import APIClient

from apps.sigmarail_bridge.graphql import RUN_EVIDENCE_NOT_RECORDED, Query
from apps.sigmarail_bridge.models import WorkspaceBacktestReference

pytestmark = pytest.mark.django_db

PACKAGES = Path(__file__).resolve().parents[4]
MCP_OPERATION = PACKAGES / "mcp-server" / "operations" / "get-sigmarail-run-facts.graphql"
STUDIO_CLIENT = PACKAGES / "webapp" / "src" / "sigmaRail" / "api" / "runFacts.ts"
DAYS = ["2025-01-02", "2025-01-03", "2025-01-06"]
RECORD = {
    "kind": "sigmarail.v3.sessions", "version": 0, "run_spec": {"start": DAYS[0], "end": DAYS[-1]},
    "decisions": [{"session": d, "data_through": d, "skipped": False} for d in DAYS],
    "slot_records": [{"session": d, "data_through": d,
                      "alpha": [{"symbol": s, "rules": [{"id": "a1", "status": "matched", "unknown": [],
                                                          "skipped": None, "effects": []}],
                                 "stopped_by": None} for s in ("AAA", "BBB")]} for d in DAYS],
    "sessions": [{"session": d, "cash": 10.0, "equity": 20.0, "total_fees": 0.0, "positions": {}, "orders": []}
                 for d in DAYS],
    "orders": [],
}


class _Rows:
    def __init__(self, rows):
        self.column_names, self.result_rows = ["artifact_json"], rows


class _Client:
    closed = False

    def query(self, sql, parameters=None):
        return _Rows([(json.dumps(RECORD),)])

    def close(self):
        self.closed = True


def _info(user):
    return SimpleNamespace(context=SimpleNamespace(user=user))


def _run(user, tenant, run_id="run-329"):
    return WorkspaceBacktestReference.objects.create(
        tenant=tenant, created_by=user, ir_id="spy-v3", job_id=run_id, run_id=run_id, status="done",
        configuration={"start_date": DAYS[0], "end_date": DAYS[-1], "strategy_schema_version": 3},
    )


def _studio_query() -> str:
    """The query document Studio sends (packages/webapp/src/sigmaRail/api/runFacts.ts)."""
    match = re.search(r"export const RUN_FACTS_QUERY = `([^`]*)`", STUDIO_CLIENT.read_text())
    assert match, "Studio's runFacts client must export RUN_FACTS_QUERY"
    return match.group(1)


def _mcp_operation() -> str:
    if not MCP_OPERATION.is_file():
        pytest.skip("the MCP server package is not in this checkout")
    return MCP_OPERATION.read_text()


def _mcp_query() -> str:
    return "\n".join(line for line in _mcp_operation().splitlines() if not line.startswith("#"))


def _post(client, query, variables):
    response = client.post("/api/graphql/", {"query": query, "variables": variables}, format="json")
    body = response.json()
    assert response.status_code == 200 and "errors" not in body, body
    return body["data"]["runFacts"]


def test_studio_and_the_mcp_tool_send_one_query_and_get_identical_results(user, tenant, tenant_membership_factory):
    """#329 done criterion: same run, view and range, identical results from both clients."""
    if not STUDIO_CLIENT.is_file() or not MCP_OPERATION.is_file():
        pytest.skip("the Studio and MCP packages are not in this checkout")
    assert " ".join(_studio_query().split()) == " ".join(_mcp_query().split())

    _run(user, tenant)
    tenant_membership_factory(user=user, tenant=tenant)
    client = APIClient()
    client.force_authenticate(user=user)
    variables = {"tenantId": to_global_id("TenantType", tenant.id), "run": "run-329", "view": "alpha",
                 "from": DAYS[1], "to": DAYS[2], "tickers": ["AAA"]}
    with patch("apps.sigmarail_bridge.graphql._clickhouse_client", side_effect=lambda: _Client()):
        studio = _post(client, _studio_query(), variables)
        mcp = _post(client, _mcp_query(), variables)
        overview = _post(client, _mcp_query(), {**variables, "view": "overview", "tickers": None})

    assert studio == mcp
    assert [r["session"] for r in mcp["rows"]] == DAYS[1:]
    assert [t["symbol"] for t in mcp["rows"][0]["traces"]] == ["AAA"]
    assert overview["evidence"] == RUN_EVIDENCE_NOT_RECORDED


def test_run_facts_and_order_events_read_an_owned_run(user, tenant):
    _run(user, tenant, "run-187")
    client = _Client()
    with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=tenant), \
            patch("apps.sigmarail_bridge.graphql._clickhouse_client", return_value=client), \
            patch("sigmarail.features.run_facts.get_run_facts",
                  return_value={"run_id": "run-187", "from": DAYS[0]}) as facts, \
            patch("sigmarail.features.backtest_report.get_backtest_order_events",
                  return_value={"run_id": "run-187", "count": 3}) as events:
        result = Query.resolve_run_facts(None, _info(user), "tenant", "run-187", "risk", from_=DAYS[0],
                                         tickers=["AAA"])
        orders = Query.resolve_sigmarail_backtest_order_events(None, _info(user), "run-187", "tenant")

    assert result == {"run_id": "run-187", "from": DAYS[0]}
    assert facts.call_args.args[1:] == ("run-187", "risk", DAYS[0], None, ["AAA"], None)
    assert facts.call_args.kwargs == {"evidence": RUN_EVIDENCE_NOT_RECORDED, "entry_session": None,
                                       "strategy": None}
    assert orders["count"] == 3 and events.call_args.args[1] == "run-187"
    assert client.closed


def test_a_run_the_tenant_does_not_own_is_not_found(user, tenant):
    with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=tenant), \
            patch("apps.sigmarail_bridge.graphql._clickhouse_client") as connect:
        facts = Query.resolve_run_facts(None, _info(user), "tenant", "someone-elses", "overview")
        orders = Query.resolve_sigmarail_backtest_order_events(None, _info(user), "someone-elses", "tenant")

    assert facts["code"] == orders["code"] == "not_found"
    connect.assert_not_called()


def test_the_series_view_returns_the_whole_run_to_its_owner(user, tenant, tenant_membership_factory):
    """#1554: through the query both clients send, with no page to continue."""
    _run(user, tenant)
    tenant_membership_factory(user=user, tenant=tenant)
    client = APIClient()
    client.force_authenticate(user=user)
    variables = {"tenantId": to_global_id("TenantType", tenant.id), "run": "run-329", "view": "series"}
    with patch("apps.sigmarail_bridge.graphql._clickhouse_client", side_effect=lambda: _Client()):
        facts = _post(client, _mcp_query(), variables)

    assert [(row["session"], row["equity"], row["exposure"]) for row in facts["rows"]] == [
        (day, 20.0, 0.5) for day in DAYS]
    assert (facts["sessions_total"], facts["next_cursor"]) == (3, None)
    assert facts["benchmark"] == {
        "ticker": None, "reason": "The benchmark's prices weren't saved with this run, so it has no benchmark line."}


def test_another_workspaces_series_reads_as_a_run_that_does_not_exist(
        user, tenant, tenant_factory, tenant_membership_factory):
    _run(user, tenant_factory(), "run-other")
    tenant_membership_factory(user=user, tenant=tenant)
    client = APIClient()
    client.force_authenticate(user=user)
    variables = {"tenantId": to_global_id("TenantType", tenant.id), "view": "series"}
    with patch("apps.sigmarail_bridge.graphql._clickhouse_client") as connect:
        other = _post(client, _mcp_query(), {**variables, "run": "run-other"})
        missing = _post(client, _mcp_query(), {**variables, "run": "no-such-run"})

    assert other == missing == {"error": "Backtest run not found.", "code": "not_found"}
    connect.assert_not_called()


class _TradeClient(_Client):
    """A run that bought AAA on the first day."""

    def query(self, sql, parameters=None):
        return _Rows([(json.dumps({**RECORD, "orders": [{
            "order_id": 1, "symbol": "AAA", "quantity": 5, "setup": "a1", "submitted_for": DAYS[0], "tag": "v3:e1",
            "events": [{"time": f"{DAYS[0]}T09:30:00", "fill_quantity": 5, "fill_price": 10.0, "fee": 0.0}]}]}),)])


def test_the_trade_view_explains_an_owned_runs_trade_and_no_other_workspaces(
        user, tenant, tenant_factory, tenant_membership_factory):
    """#1558: through the query both clients send. Labels come from the copy stored with the run."""
    owned = _run(user, tenant)
    owned.strategy_snapshot = {"kind": "sigmarail.strategy", "version": 3,
                               "execution": {"rules": [{"id": "e1", "label": "Buy at the open"}]}}
    owned.save()
    _run(user, tenant_factory(), "run-other")
    tenant_membership_factory(user=user, tenant=tenant)
    client = APIClient()
    client.force_authenticate(user=user)
    variables = {"tenantId": to_global_id("TenantType", tenant.id), "view": "trade", "tickers": ["AAA"],
                 "entrySession": DAYS[0]}
    with patch("apps.sigmarail_bridge.graphql._clickhouse_client", side_effect=lambda: _TradeClient()) as connect:
        facts = _post(client, _mcp_query(), {**variables, "run": "run-329"})
        assert connect.call_count == 1
        other = _post(client, _mcp_query(), {**variables, "run": "run-other"})
        assert connect.call_count == 1

    assert (facts["trade"]["ticker"], facts["trade"]["entry_session"], facts["trade"]["open"]) == ("AAA", DAYS[0], True)
    assert [row["step"] for row in facts["rows"]] == ["screen", "alpha", "portfolio", "orders", "stops", "close"]
    assert facts["rows"][3]["orders"][0]["rule"]["label"] == "Buy at the open"
    assert facts["rows"][3]["orders"][0]["fill_quantity"] == 5
    assert other == {"error": "Backtest run not found.", "code": "not_found"}


def test_only_the_paged_views_are_described_as_limited_to_260_sessions():
    described = " ".join(Query._meta.fields["run_facts"].description.split())
    tool = " ".join(_mcp_operation().split())
    for text in (described, tool):
        assert text.count("260 sessions") == 1
        assert "Every view except series and trade returns at most 260 sessions per read" in text
        assert (
            "The series view covers the whole run in one read, without pages. For each session returned "
            "it gives the strategy's equity in dollars; the total return of the strategy and of the "
            "benchmark, each as a line starting at 100; the drawdown of each; the share of equity "
            "invested; and whether the strategy's risk switch (its market regime) was on, as the run "
            "recorded it for that session. Drawdowns and the share invested are fractions (0.12 = 12%). A "
            "run of up to 1,000 sessions returns every session. A longer run is shortened to at most "
            "1,000 sessions, which always include the first and last sessions and every line's highs, "
            "lows and deepest drawdown. The answer says how many sessions the run has, how many are "
            "drawn, and whether it was shortened. In a shortened run, don't count sessions or risk switch "
            "changes from the rows, because some sessions are left out. A risk switch the run didn't "
            "record is unknown, not off, and the answer says so.") in text
        assert (
            "The trade view explains one trade of a backtest: pass one ticker, and the session of the trade's first "
            "fill as entrySession. It returns what the run recorded, in order: the screen, the Alpha rule, the "
            "Portfolio target and any limit that cut it, the orders and fills, each stop change, and what closed the "
            "trade. Weights are fractions of equity (0.12 = 12%); slippage is in dollars and in basis points. "
            '"Not recorded" means the run didn\'t keep the value, "No value" means the run recorded it as missing, and '
            '"Not checked" means the rule was skipped, with why.') in text


def test_the_mcp_serves_run_facts_in_place_of_the_session_record_tool():
    """ADR 0061 rule 4: one tool replaces the 40-session record tool."""
    operations = PACKAGES / "mcp-server" / "operations"
    if not operations.is_dir():
        pytest.skip("the MCP server package is not in this checkout")
    assert not (operations / "get-sigmarail-backtest-session-record.graphql").exists()
    assert "query GetSigmaRailRunFacts(" in MCP_OPERATION.read_text()
    schema = build_schema(
        (PACKAGES / "webapp-libs" / "webapp-api-client" / "graphql" / "schema" / "api.graphql").read_text()
    )
    run_facts = schema.query_type.fields["runFacts"]
    # The arguments in any order: the file keeps the backend's declaration order (#910).
    assert {name: str(arg.type) for name, arg in run_facts.args.items()} == {
        "tenantId": "ID!", "run": "String!", "view": "String!", "from": "String", "to": "String",
        "tickers": "[String!]", "cursor": "String", "entrySession": "String",
    }
    assert str(run_facts.type) == "GenericScalar"
    assert "sigmarailBacktestSessionRecord" not in schema.query_type.fields
