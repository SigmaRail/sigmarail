"""PreviewSigmaRailScreen's document form: the Universe funnel through GraphQL and the MCP (#272)."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from graphql import parse, validate

from apps.sigmarail_bridge.graphql import Query
from apps.sigmarail_bridge.universe_funnel import document_funnel
from config.schema import schema

pytestmark = pytest.mark.django_db

OPERATION = Path(__file__).resolve().parents[4] / "mcp-server" / "operations" / "preview-sigmarail-screen.graphql"


def _ref(field):
    return {"type": "ref", "ns": "row", "field": field}


DOCUMENT = {
    "params": {"floor": {"type": "number", "value": 10, "min": 1, "max": 100}},
    "defs": {},
    "universe": {"query": {
        "type": "query", "version": 3, "from": "screener",
        "fields": {"ticker": _ref("ticker")},
        "where": {"type": "all", "items": [
            {"type": "gte", "left": _ref("closeunadj"), "right": {"type": "ref", "ns": "param", "field": "floor"}},
            {"type": "gt", "left": _ref("close"),
             "right": {"type": "lag", "of": _ref("close"), "sessions": {"type": "lit", "value": 1}}},
        ]},
        "limit": {"type": "lit", "value": 1},
    }},
}


class _Result:
    def __init__(self, names, rows):
        self.column_names, self.result_rows = names, rows


class _Client:
    def __init__(self, rows):
        self.rows, self.calls, self.closed = rows, [], False

    def query(self, sql, parameters=None):
        self.calls.append((sql, parameters))
        return _Result(["ticker", "line_0", "line_1"], self.rows)

    def close(self):
        self.closed = True


def _info(user):
    return SimpleNamespace(context=SimpleNamespace(user=user))


def _preview(user, tenant, **kwargs):
    with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=tenant):
        return Query.resolve_sigmarail_screen_preview(None, _info(user), as_of="2026-12-04", tenant_id="t", **kwargs)


def test_a_document_returns_its_funnel_from_one_scan(user, tenant):
    client = _Client([("A", 1, 1), ("B", 1, None), ("C", 0, 1)])
    with patch("apps.sigmarail_bridge.universe_funnel._screen_query_client", return_value=client):
        out = _preview(user, tenant, document=DOCUMENT)

    assert len(client.calls) == 1 and client.closed
    assert client.calls[0][1]["as_of"] == "2026-12-04" and "history_from" in client.calls[0][1]
    assert out["rows_scanned"] == 3 and out["matched"] == 1 and out["members"] == 1
    assert [(l["path"], l["after"], l["removes_alone"], l["redundant"]) for l in out["lines"]] == [
        ("universe.query.where.items[0]", 2, 1, False), ("universe.query.where.items[1]", 1, 1, False)]
    assert out["lines"][1]["unknown"] == 1


def test_an_invalid_universe_query_comes_back_as_diagnostics_without_a_scan(user, tenant):
    broken = {**DOCUMENT, "universe": {"query": {**DOCUMENT["universe"]["query"],
                                                 "where": {"type": "gt", "left": _ref("nope"), "right": _ref("close")}}}}
    client = _Client([])
    with patch("apps.sigmarail_bridge.universe_funnel._screen_query_client", return_value=client):
        out = _preview(user, tenant, document=broken)
    assert out["code"] == "invalid_universe_query" and client.calls == []
    assert {d["code"] for d in out["diagnostics"]} == {"unknown_field"}


@pytest.mark.parametrize("kwargs", [{}, {"spec": {"version": 1}, "document": DOCUMENT}])
def test_exactly_one_of_spec_or_document(user, tenant, kwargs):
    from rest_framework.exceptions import ValidationError

    with pytest.raises(ValidationError):
        _preview(user, tenant, **kwargs)


def test_a_query_time_limit_is_a_clear_error():
    from apps.sigmarail_bridge.core_data import QueryTimeLimitExceeded

    class _Slow(_Client):
        def query(self, sql, parameters=None):
            raise QueryTimeLimitExceeded("the screen time limit ran out")

    out = document_funnel(DOCUMENT, "2026-12-04", client=_Slow([]))
    assert out["code"] == "query_time_limit"


def test_the_mcp_operation_takes_spec_or_document_on_the_backend_schema():
    if not OPERATION.is_file():
        pytest.skip("the MCP package is not in this checkout")
    source = "\n".join(line for line in OPERATION.read_text().splitlines() if not line.startswith("#"))
    assert not validate(schema.graphql_schema, parse(source))
    assert "$spec: GenericScalar," in source and "$document: GenericScalar" in source
