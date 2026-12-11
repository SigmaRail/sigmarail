"""sigmarailQueryPreview: a version 3 query's rows and total at one session (#973)."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from graphql import parse, validate

from apps.sigmarail_bridge.graphql import Query
from config.schema import schema

pytestmark = pytest.mark.django_db


def _ref(field, ns="row"):
    return {"type": "ref", "ns": ns, "field": field}


QUERY = {
    "type": "query", "version": 3, "from": "screener",
    "fields": {"ticker": _ref("ticker"), "above": _ref("price_above_sma50d")},
    "where": {"type": "gte", "left": _ref("closeunadj"), "right": _ref("floor", "param")},
    "order_by": [{"expr": _ref("ticker"), "direction": "asc"}],
    "limit": {"type": "lit", "value": 2},
}


class _Result:
    def __init__(self, names, rows):
        self.column_names, self.result_rows = names, rows


class _Client:
    """The members query answers ``rows``; the count query answers ``total``."""

    def __init__(self, rows, total):
        self.rows, self.total, self.calls, self.closed = rows, total, [], False

    def query(self, sql, parameters=None, settings=None):
        self.calls.append((sql, dict(parameters or {})))
        if sql.startswith("SELECT count() FROM ("):
            # The count's own statement sets join_use_nulls (ADR 0071 rule 2).
            assert settings == {"join_use_nulls": 1}
            return _Result(["count()"], [(self.total,)])
        return _Result(["ticker", "above"], self.rows)

    def close(self):
        self.closed = True


def _preview(user, tenant, client, **kwargs):
    info = SimpleNamespace(context=SimpleNamespace(user=user))
    with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=tenant), \
            patch("apps.sigmarail_bridge.query_preview._screen_query_client", return_value=client):
        return Query.resolve_sigmarail_query_preview(None, info, as_of="2026-12-04", tenant_id="t", **kwargs)


def test_a_version_3_query_returns_its_rows_and_its_total_before_the_limit(user, tenant):
    client = _Client([("AAA", 1), ("BBB", 0)], total=37)
    out = _preview(user, tenant, client, query=QUERY, params={"floor": 10})

    assert out["as_of"] == "2026-12-04"
    assert out["rows"] == [{"ticker": "AAA", "above": True}, {"ticker": "BBB", "above": False}]
    assert (out["count"], out["total"]) == (2, 37)
    assert out["sql_hash"].startswith("sha256:")
    (members_sql, members_args), (count_sql, count_args) = client.calls
    assert count_sql == f"SELECT count() FROM ({members_sql})"
    assert members_args["row_limit"] == 2 and count_args["row_limit"] == 2**64 - 1
    assert members_args["as_of"] == count_args["as_of"] == "2026-12-04"
    assert client.closed


def test_an_invalid_query_returns_its_diagnostics_without_a_read(user, tenant):
    client = _Client([], total=0)
    broken = {**QUERY, "where": {"type": "gt", "left": _ref("no_such_field"), "right": {"type": "lit", "value": 1}}}
    out = _preview(user, tenant, client, query=broken, params={"floor": 10})

    assert out["code"] == "invalid_universe_query"
    assert [d["path"] for d in out["diagnostics"]] and all(
        {"code", "path", "message"} <= set(d) for d in out["diagnostics"])
    assert client.calls == []


def test_a_limited_query_whose_statement_lacks_row_limit_raises(user, tenant):
    compiled = ("SELECT ticker FROM screener_price_tech_daily LIMIT 2", {"as_of": "2026-12-04"})
    real = __import__("sigmarail.universe_v3", fromlist=["compile_universe_query"]).compile_universe_query

    def without_row_limit(query, as_of, params=None):
        checked, _, _ = real(query, as_of, params)
        return (checked, *compiled)

    with patch("sigmarail.universe_v3.compile_universe_query", side_effect=without_row_limit), \
            pytest.raises(RuntimeError, match="no row_limit parameter"):
        _preview(user, tenant, _Client([], total=0), query=QUERY, params={"floor": 10})


def test_a_query_without_a_limit_counts_its_own_statement(user, tenant):
    client = _Client([("AAA", 1)], total=1)
    out = _preview(user, tenant, client, query={**QUERY, "limit": None}, params={"floor": 10})
    (members_sql, members_args), (_, count_args) = client.calls
    assert "row_limit" not in members_args and count_args == members_args and out["total"] == 1


def test_the_field_is_in_the_schema():
    document = parse(
        'query { sigmarailQueryPreview(query: {}, asOf: "2026-12-04", params: {}, tenantId: "t") }'
    )
    assert validate(schema.graphql_schema, document) == []
