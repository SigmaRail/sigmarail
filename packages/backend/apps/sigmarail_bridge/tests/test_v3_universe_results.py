"""Studio's v3 Universe tab endpoints (issue #193): members and history of the document's query."""

from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from graphql_relay import to_global_id
from rest_framework.test import APIClient

from .v3_examples import example

pytestmark = pytest.mark.django_db


class _Client:
    """Every table of the screener holds a row on 2026-11-27."""
    closed = 0
    time_limits = []

    def __init__(self, *, time_limit=None):
        _Client.time_limits.append(time_limit)

    def query(self, sql, parameters):
        assert sql.startswith("SELECT DISTINCT date FROM "), sql
        day = date(2026, 11, 27)
        return SimpleNamespace(result_rows=[(day,)] if parameters["first"] <= day <= parameters["last"] else [])

    def close(self):
        _Client.closed += 1


def _post(user, tenant, tenant_membership_factory, path, body):
    from apps.multitenancy.models import TenantMembership

    if not TenantMembership.objects.filter(user=user, tenant=tenant).exists():
        tenant_membership_factory(user=user, tenant=tenant)
    client = APIClient()
    client.force_authenticate(user=user)
    return client.post(path, body, format="json", HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id))


def test_members_runs_the_document_query(user, tenant, tenant_membership_factory):
    document = example("spy-buy-and-hold")
    seen = {}

    def members(doc, as_of, client=None):
        seen.update(doc=doc, as_of=as_of, client=client)
        return {"as_of": "2026-11-27", "rows": [{"ticker": "SPY"}], "count": 1}

    _Client.closed = 0
    with patch("apps.sigmarail_bridge.core_data._clickhouse_client", _Client), \
            patch("sigmarail.universe_v3_results.universe_members", members):
        response = _post(user, tenant, tenant_membership_factory, "/api/strategy/v3/universe/members",
                         {"document": document, "as_of": "2026-11-28"})

    assert response.status_code == 200, response.json()
    assert response.json()["rows"] == [{"ticker": "SPY"}]
    assert seen["doc"] == document and seen["as_of"] == "2026-11-28"
    assert _Client.closed == 1


def test_history_passes_the_window_and_a_client_factory(user, tenant, tenant_membership_factory):
    seen = {}

    def history(doc, start, end, max_points, client=None, client_factory=None):
        seen.update(start=start, end=end, max_points=max_points, factory=client_factory)
        return {"dates": [start, end], "member_counts": [1, 1], "sector_counts": [], "summary": {}}

    with patch("apps.sigmarail_bridge.core_data._clickhouse_client", _Client), \
            patch("sigmarail.universe_v3_results.universe_history", history):
        response = _post(user, tenant, tenant_membership_factory, "/api/strategy/v3/universe/history",
                         {"document": example("spy-buy-and-hold"), "start_date": "2025-11-28",
                          "end_date": "2026-11-28", "max_points": 30})

    assert response.status_code == 200, response.json()
    from apps.sigmarail_bridge.core_data import _DeadlineClient

    factory = seen.pop("factory")
    assert seen == {"start": "2025-11-28", "end": "2026-11-28", "max_points": 30}
    # The factory gives clients that share the request's screen time limit (#420).
    with patch("apps.sigmarail_bridge.core_data._clickhouse_client", _Client):
        assert isinstance(factory(), _DeadlineClient)


def test_invalid_requests_are_400(user, tenant, tenant_membership_factory):
    from sigmarail.universe_v3 import UniverseQueryError

    def invalid(*args, **kwargs):
        raise UniverseQueryError([{"code": "type_mismatch", "path": "where", "message": "not true/false"}])

    path = "/api/strategy/v3/universe/members"
    assert _post(user, tenant, tenant_membership_factory, path, {"as_of": "2026-11-28"}).status_code == 400
    assert _post(user, tenant, tenant_membership_factory, path,
                 {"document": {}, "as_of": "Friday"}).status_code == 400
    with patch("apps.sigmarail_bridge.core_data._clickhouse_client", _Client), \
            patch("sigmarail.universe_v3_results.universe_members", invalid):
        response = _post(user, tenant, tenant_membership_factory, path,
                         {"document": example("spy-buy-and-hold"), "as_of": "2026-11-28"})
    assert response.status_code == 400
    assert response.json()["diagnostics"][0]["path"] == "where"


def test_warehouse_failure_is_502(user, tenant, tenant_membership_factory):
    def broken(*args, **kwargs):
        raise RuntimeError("connection refused")

    with patch("apps.sigmarail_bridge.core_data._clickhouse_client", _Client), \
            patch("sigmarail.universe_v3_results.universe_history", broken):
        response = _post(user, tenant, tenant_membership_factory, "/api/strategy/v3/universe/history",
                         {"document": example("spy-buy-and-hold"), "start_date": "2025-11-28",
                          "end_date": "2026-11-28"})
    assert response.status_code == 502


def _draft_without_portfolio_allocation():
    """A new draft: the Universe query is written; Portfolio's allocation is not (#441)."""
    document = example("spy-buy-and-hold")
    allocation = document["portfolio"]["allocation"]
    for key in ("overflow", "max_positions", "max_weight"):
        allocation[key] = None
    return document


def test_members_preview_a_draft_whose_portfolio_allocation_is_unset(user, tenant, tenant_membership_factory):
    seen = {}

    def execute(query_json, session, params, client=None):
        seen.update(query=query_json, session=session, params=params)
        return {"rows": [{"ticker": "SPY"}], "sql_hash": "sha256:x"}

    with patch("apps.sigmarail_bridge.core_data._clickhouse_client", _Client), \
            patch("sigmarail.universe_v3_results.latest_session", return_value="2026-11-27"), \
            patch("sigmarail.universe_v3_results.execute_universe_query", execute), \
            patch("sigmarail.universe_v3_results.sector_summary", return_value={"sectors": []}):
        response = _post(user, tenant, tenant_membership_factory, "/api/strategy/v3/universe/members",
                         {"document": _draft_without_portfolio_allocation(), "as_of": "2026-11-28"})

    assert response.status_code == 200, response.json()
    assert response.json()["rows"] == [{"ticker": "SPY"}]
    assert seen["session"] == "2026-11-27"
    assert seen["params"] == {"target": 0.95}


def test_history_previews_a_draft_whose_portfolio_allocation_is_unset(user, tenant, tenant_membership_factory):
    with patch("apps.sigmarail_bridge.core_data._clickhouse_client", _Client), \
            patch("sigmarail.universe_v3_results.sessions_between", return_value=["2026-11-27"]), \
            patch("sigmarail.universe_v3_results.sector_counts", return_value=[("Unknown", 1)]):
        response = _post(user, tenant, tenant_membership_factory, "/api/strategy/v3/universe/history",
                         {"document": _draft_without_portfolio_allocation(), "start_date": "2026-11-27",
                          "end_date": "2026-11-28"})

    assert response.status_code == 200, response.json()
    assert response.json()["member_counts"] == [1]


def test_a_query_that_cannot_run_is_a_plain_message_about_the_query(user, tenant, tenant_membership_factory):
    document = _draft_without_portfolio_allocation()
    fields = document["universe"]["query"]["fields"]
    fields["symbol"] = fields.pop("ticker")  # returns the ticker under another name

    with patch("apps.sigmarail_bridge.core_data._clickhouse_client", _Client):
        response = _post(user, tenant, tenant_membership_factory, "/api/strategy/v3/universe/members",
                         {"document": document, "as_of": "2026-11-28"})

    assert response.status_code == 400
    body = response.json()
    assert body["diagnostics"][0]["path"] == "universe.query.fields"
    assert "must return ticker" in body["detail"]
    assert "pydantic" not in body["detail"] and "StrategyDocument" not in body["detail"]


def test_universe_query_past_the_time_limit_is_a_clear_503(user, tenant, tenant_membership_factory, settings):
    from clickhouse_connect.driver.exceptions import DatabaseError

    settings.SIGMARAIL_SCREEN_QUERY_TIME_LIMIT_SECONDS = 7

    def slow(*args, **kwargs):
        raise DatabaseError("Code: 159. DB::Exception: Timeout exceeded: maximum: 7000 ms. (TIMEOUT_EXCEEDED)")

    _Client.time_limits = []
    with patch("apps.sigmarail_bridge.core_data._clickhouse_client", _Client), \
            patch("sigmarail.universe_v3_results.universe_history", slow):
        response = _post(user, tenant, tenant_membership_factory, "/api/strategy/v3/universe/history",
                         {"document": example("spy-buy-and-hold"), "start_date": "2025-11-28",
                          "end_date": "2026-11-28"})
    assert response.status_code == 503
    assert response.json()["code"] == "query_time_limit"
    assert response.json()["time_limit_seconds"] == 7
    assert _Client.time_limits == [7]
