"""Each template row's "usable in a strategy" answer, and the screen conversion (ADR 0071 rule 7, #624)."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from graphql import parse, validate

from apps.sigmarail_bridge.graphql import Query
from config.schema import schema
from sigmarail_spec.screen_to_v3 import screen_to_v3_query

pytestmark = pytest.mark.django_db


def _call(resolver, user, tenant, **kwargs):
    info = SimpleNamespace(context=SimpleNamespace(user=user))
    with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=tenant):
        return resolver(None, info, tenant_id="t", **kwargs)


def test_every_template_row_carries_the_answer_the_spec_computes(user, tenant):
    from sigmarail.features.template_catalog import get_template, list_templates

    rows = _call(Query.resolve_sigmarail_templates, user, tenant)["templates"]
    assert [r["id"] for r in rows] == [r["id"] for r in list_templates()]
    for row in rows:
        answer = row["usable_in_strategy"]
        if row["kind"] == "screener" and row["id"] == "julian_komar_growth_leaders":
            # Listed with no definition (#991): the same answer the converter gave an empty screen.
            assert answer == screen_to_v3_query({})
        elif row["kind"] == "screener":
            assert answer == {"usable": True, "query": get_template(row["id"])["body"]}, row["id"]
        else:
            assert answer["usable"] is False and answer["code"] == "legacy_strategy_preset"
        if not answer["usable"]:
            assert {"code", "reason", "field", "place"} <= set(answer)


def test_each_built_in_screen_is_usable_as_its_version_3_query():
    """ADR 0113 rule 4 (#1142): a built-in screen is its version 3 query; a retired one isn't listed."""
    from sigmarail.features.template_catalog import get_template

    rows = {r["id"]: r for r in _call(Query.resolve_sigmarail_templates, None, None, kind="screener")["templates"]}
    assert len(rows) == 30
    assert "garp_minervini_forecast_template" not in rows and "insider_cluster_buy" not in rows
    leaders = rows["leaders"]["usable_in_strategy"]
    assert leaders == {"usable": True, "query": get_template("leaders")["body"]}
    assert leaders["query"]["limit"] == {"type": "lit", "value": 50}
    assert leaders["query"]["order_by"][0] == {"expr": {"type": "ref", "ns": "row", "field": "overall_score"},
                                               "direction": "desc"}


def test_the_screen_conversion_answers_a_saved_screen(user, tenant):
    spec = {"from": "screener", "select": ["ticker"],
            "where": {"type": "gte", "left": {"type": "col", "name": "rs_rating"}, "right": {"type": "lit", "value": 90}},
            "limit_per_day": 10}
    out = _call(Query.resolve_sigmarail_screen_to_v3_query, user, tenant, spec=spec)
    assert out["usable"] is True and out["query"]["limit"] == {"type": "lit", "value": 10}


def test_the_fields_are_in_the_schema():
    document = parse('query { sigmarailScreenToV3Query(spec: {}, tenantId: "t") sigmarailTemplates(tenantId: "t") }')
    assert validate(schema.graphql_schema, document) == []
