"""Studio's v3 Universe tab endpoints (issue #193): members and history of the document's query."""

from unittest.mock import patch

import pytest
from graphql_relay import to_global_id
from rest_framework.test import APIClient

from .v3_examples import example

pytestmark = pytest.mark.django_db


class _Client:
    closed = 0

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
    assert seen == {"start": "2025-11-28", "end": "2026-11-28", "max_points": 30, "factory": _Client}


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
