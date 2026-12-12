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
        if row["kind"] == "screener":
            assert answer == screen_to_v3_query(get_template(row["id"]).get("body")), row["id"]
        else:
            assert answer["usable"] is False and answer["code"] == "legacy_strategy_preset"
        if not answer["usable"]:
            assert {"code", "reason", "field", "place"} <= set(answer)


def test_a_built_in_template_that_reads_a_held_out_field_names_it():
    rows = {r["id"]: r for r in _call(Query.resolve_sigmarail_templates, None, None, kind="screener")["templates"]}
    garp = rows["garp_minervini_forecast_template"]["usable_in_strategy"]
    assert garp["usable"] is False and garp["code"] == "not_point_in_time" and garp["place"]
    assert garp["field"] == "mrt_epsdil" and "comes from restated company figures" in garp["reason"]
    # overall_score is point in time since ADR 0106 (#983), so leaders now converts.
    assert rows["leaders"]["usable_in_strategy"]["usable"] is True
    cluster = rows["insider_cluster_buy"]["usable_in_strategy"]
    assert (cluster["code"], cluster["field"]) == ("not_point_in_time", "insider_cluster_buy_flag")
    assert rows["high_rs"]["usable_in_strategy"]["usable"] is True


def test_the_screen_conversion_answers_a_saved_screen(user, tenant):
    spec = {"from": "screener", "select": ["ticker"],
            "where": {"type": "gte", "left": {"type": "col", "name": "rs_rating"}, "right": {"type": "lit", "value": 90}},
            "limit_per_day": 10}
    out = _call(Query.resolve_sigmarail_screen_to_v3_query, user, tenant, spec=spec)
    assert out["usable"] is True and out["query"]["limit"] == {"type": "lit", "value": 10}


def test_the_fields_are_in_the_schema():
    document = parse('query { sigmarailScreenToV3Query(spec: {}, tenantId: "t") sigmarailTemplates(tenantId: "t") }')
    assert validate(schema.graphql_schema, document) == []
