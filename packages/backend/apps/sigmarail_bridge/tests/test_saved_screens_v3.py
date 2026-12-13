"""Saved screens are version 3 queries (ADR 0113 rules 1 and 5, #1142), on synthetic rows."""

from io import StringIO
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
from django.core.management import call_command
from django.db import connection
from graphql_relay import to_global_id
from rest_framework.test import APIClient

from apps.sigmarail_bridge.graphql import Mutation
from apps.sigmarail_bridge.models import WorkspaceScreen

from .test_screen_templates import PACKAGED_SCREEN_IDS

pytestmark = pytest.mark.django_db


def ref(field):
    return {"type": "ref", "ns": "row", "field": field}


def lit(value):
    return {"type": "lit", "value": value}


def col(name):
    return {"type": "col", "name": name}


# A version 3 query whose fields are not in name order: the order is the screen's column order.
QUERY = {
    "type": "query", "version": 3, "from": "screener",
    "fields": {"ticker": ref("ticker"), "rs_rating": ref("rs_rating"), "close": ref("close"),
               "atr_14_pct": ref("atr_14_pct")},
    "where": {"type": "gte", "left": ref("rs_rating"), "right": lit(80)},
    "order_by": [{"expr": ref("rs_rating"), "direction": "desc"}],
    "limit": lit(25),
}

V1 = {"version": 1, "from": "daily_screener", "select": ["ticker", "close", "rs_rating"],
      "where": {"type": "all", "items": [{"type": "gte", "left": col("rs_rating"), "right": lit(80)}]},
      "order_by": [{"field": "rs_rating", "direction": "desc"}], "limit_per_day": 25}
V1_AS_V3 = {
    "type": "query", "version": 3, "from": "screener",
    "fields": {"ticker": ref("ticker"), "close": ref("close"), "rs_rating": ref("rs_rating")},
    "where": {"type": "all", "items": [{"type": "gte", "left": ref("rs_rating"), "right": lit(80)}]},
    "order_by": [{"expr": ref("rs_rating"), "direction": "desc"}, {"expr": ref("ticker"), "direction": "asc"}],
    "limit": lit(25),
}
V2 = {"version": 2, "spine": "screener_price_tech_daily", "select": ["ticker", "close"],
      "where": {"type": "eq", "left": col("price_above_sma50d"), "right": lit(1)},
      "order_by": [{"field": "close", "direction": "asc"}]}
V2_AS_V3 = {
    "type": "query", "version": 3, "from": "screener",
    "fields": {"ticker": ref("ticker"), "close": ref("close")},
    "where": {"type": "eq", "left": ref("price_above_sma50d"), "right": lit(True)},
    "order_by": [{"expr": ref("close"), "direction": "asc"}, {"expr": ref("ticker"), "direction": "asc"}],
    "limit": None,
}
RESTATED = {"version": 1, "from": "daily_screener", "select": ["ticker"],
            "where": {"type": "gte", "left": col("mrt_roe"), "right": lit(0.2)}}
RESTATED_REASON = ("Its condition “Return on equity, trailing 12 months, restated” comes from restated company "
                   "figures, which show values that were not known on that date, so a backtest could see the future.")
MIN_RS = {"type": "ref", "ns": "param", "field": "min_rs"}
WITH_PARAMS = {"query": {**QUERY, "where": {"type": "gte", "left": ref("rs_rating"), "right": MIN_RS}},
               "params": {"min_rs": {"type": "number", "value": 80}}}


def _client(user, tenant, tenant_membership_factory):
    tenant_membership_factory(user=user, tenant=tenant)
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _call(client, method, tenant, path, body=None):
    return getattr(client, method)(path, body, format="json", HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id))


def _row(tenant, user, name, spec, **extra):
    return WorkspaceScreen.objects.create(
        tenant=tenant, created_by=user, owner_user=user, name=name, spec=spec, **extra)


# --- Save accepts only a bare version 3 query -------------------------------------------------------------------

REFUSED = {
    "schema 2": (V1, "invalid_shape", "version"),
    "query holder": ({"query": QUERY}, "invalid_shape", "from"),
    "parameter": ({**QUERY, "where": {"type": "gte", "left": ref("rs_rating"),
                                      "right": {"type": "ref", "ns": "param", "field": "min_rs"}}},
                  "unknown_field", "where.right"),
    "definition": ({**QUERY, "where": {"type": "ref", "ns": "def", "field": "leaders"}}, "unknown_field", "where"),
}


@pytest.mark.parametrize("case", sorted(REFUSED))
def test_the_rest_save_refuses_anything_but_a_bare_version_3_query(case, user, tenant, tenant_membership_factory):
    spec, code, path = REFUSED[case]
    client = _client(user, tenant, tenant_membership_factory)
    created = _call(client, "post", tenant, "/api/screens/saved", {"name": "Refused", "spec": spec})
    assert created.status_code == 400
    body = created.json()
    assert body["code"] == "invalid_universe_query"
    assert (body["diagnostics"][0]["code"], body["diagnostics"][0]["path"]) == (code, path)
    screen = _row(tenant, user, "Kept", QUERY)
    updated = _call(client, "put", tenant, f"/api/screens/saved/{screen.id}", {"name": "Kept", "spec": spec})
    assert updated.status_code == 400 and updated.json()["code"] == "invalid_universe_query"
    screen.refresh_from_db()
    assert screen.spec == QUERY
    assert list(WorkspaceScreen.objects.values_list("name", flat=True)) == ["Kept"]


@pytest.mark.parametrize("case", sorted(REFUSED))
def test_the_mcp_save_refuses_anything_but_a_bare_version_3_query(case, user, tenant, tenant_membership_factory):
    spec, code, path = REFUSED[case]
    tenant_membership_factory(user=user, tenant=tenant)
    info = SimpleNamespace(context=SimpleNamespace(user=user))
    with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=tenant):
        out = Mutation.resolve_sigmarail_save_screen(None, info, "t", "Refused", spec)
    assert (out["ok"], out["code"], out["status"]) == (False, "invalid_universe_query", 400)
    assert (out["details"]["diagnostics"][0]["code"], out["details"]["diagnostics"][0]["path"]) == (code, path)
    assert not WorkspaceScreen.objects.exists()


def test_the_mcp_save_writes_a_version_3_query(user, tenant, tenant_membership_factory):
    tenant_membership_factory(user=user, tenant=tenant)
    info = SimpleNamespace(context=SimpleNamespace(user=user))
    with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=tenant):
        out = Mutation.resolve_sigmarail_save_screen(None, info, "t", "Leaders", QUERY)
    assert (out["ok"], out["status"]) == (True, 201)
    assert WorkspaceScreen.objects.get(name="Leaders").spec == QUERY


def test_a_saved_screen_keeps_its_column_order(user, tenant, tenant_membership_factory):
    """The Architect's change for T2 (#1142): stored as json, not jsonb, so the fields keep their order."""
    client = _client(user, tenant, tenant_membership_factory)
    created = _call(client, "post", tenant, "/api/screens/saved", {"name": "Ordered", "spec": QUERY})
    assert created.status_code == 201
    with connection.cursor() as cursor:
        cursor.execute("SELECT spec::text FROM sigmarail_bridge_workspacescreen WHERE name = %s", ["Ordered"])
        stored = cursor.fetchone()[0]
    assert stored.index('"rs_rating": {') < stored.index('"close": {') < stored.index('"atr_14_pct": {')
    screen = WorkspaceScreen.objects.get(name="Ordered")
    assert list(screen.spec["fields"]) == ["ticker", "rs_rating", "close", "atr_14_pct"]
    listed = _call(client, "get", tenant, "/api/screens/saved").json()["screens"]
    (mine,) = [s for s in listed if s["name"] == "Ordered"]
    assert list(mine["spec"]["fields"]) == ["ticker", "rs_rating", "close", "atr_14_pct"]


# --- The list: version 3 screens only, and the person's unlisted ones ------------------------------------------

def test_the_list_serves_version_3_screens_and_names_the_persons_unlisted_ones(
    user, user_factory, tenant, tenant_membership_factory
):
    client = _client(user, tenant, tenant_membership_factory)
    other = user_factory()
    tenant_membership_factory(user=other, tenant=tenant)
    mine = _row(tenant, user, "Mine", QUERY)
    shared = WorkspaceScreen.objects.create(tenant=tenant, name="Team", spec=V1_AS_V3, is_shared=True)
    _row(tenant, other, "Theirs, old", RESTATED)
    restated = _row(tenant, user, "Restated", RESTATED)
    held = _row(tenant, user, "Held", WITH_PARAMS)
    pending = _row(tenant, user, "Pending", V1)
    bare_holder = _row(tenant, user, "Holder", {"query": QUERY})

    with patch("apps.sigmarail_bridge.views.dispatch_api_request") as legacy:
        body = _call(client, "get", tenant, "/api/screens/saved").json()
    legacy.assert_not_called()

    system = {s["id"] for s in body["screens"] if s["is_system"]}
    assert system == PACKAGED_SCREEN_IDS
    assert [(s["id"], s["is_shared"]) for s in body["screens"] if not s["is_system"]] == [
        (str(mine.id), False), (str(shared.id), True)]
    assert body["count"] == 31
    assert body["unlisted"] == [
        # Read from the row's shape (#1142 words): no converter call.
        {"id": str(held.id), "name": "Held", "reason": (
            "It uses parameters or named definitions, which a saved screen can't hold. "
            "Rebuild it without them in the query editor and save it again.")},
        # A {query} holder with nothing else converts: the migration unwraps it.
        {"id": str(bare_holder.id), "name": "Holder", "reason": None},
        {"id": str(pending.id), "name": "Pending", "reason": None},
        {"id": str(restated.id), "name": "Restated", "reason": RESTATED_REASON},
    ]
    assert "shared_catalog_warning" not in body


def test_an_unlisted_screen_is_kept_unchanged(user, tenant, tenant_membership_factory):
    client = _client(user, tenant, tenant_membership_factory)
    restated = _row(tenant, user, "Restated", RESTATED)
    response = _call(client, "put", tenant, f"/api/screens/saved/{restated.id}", {"name": "Restated", "spec": QUERY})
    assert response.status_code == 404
    restated.refresh_from_db()
    assert restated.spec == RESTATED


def test_saving_a_shared_screen_saves_a_copy(user, tenant, tenant_membership_factory):
    client = _client(user, tenant, tenant_membership_factory)
    shared = WorkspaceScreen.objects.create(tenant=tenant, name="Team", spec=V1_AS_V3, is_shared=True)
    response = _call(client, "put", tenant, f"/api/screens/saved/{shared.id}", {"name": "My copy", "spec": QUERY})
    assert response.status_code == 201
    assert response.json()["is_shared"] is False
    shared.refresh_from_db()
    assert shared.spec == V1_AS_V3
    assert WorkspaceScreen.objects.get(name="My copy").owner_user == user


# --- The one-time migration -----------------------------------------------------------------------------------

def _legacy(screens):
    return httpx.Response(200, request=httpx.Request("GET", "http://studio-api.internal/api/screens/saved"),
                          json={"screens": screens})


LEGACY_SHARED = [
    {"id": "system-1", "name": "Built in", "is_system": True, "spec": V1},
    {"id": 7, "name": "Old team screen", "is_system": False, "description": "Kept from Studio", "spec": V2},
    {"id": 8, "name": "Old restated", "is_system": False, "spec": RESTATED},
]


def _convert(tenant, *args):
    out = StringIO()
    with patch("apps.sigmarail_bridge.views.dispatch_api_request", return_value=_legacy(LEGACY_SHARED)), \
            patch("apps.sigmarail_bridge.stored_screens.screen_saved") as registered:
        call_command("convert_saved_screens", "--tenant", str(tenant.pk), *args, stdout=out)
    return out.getvalue(), registered


def _rows(user, tenant):
    return {
        "v1": _row(tenant, user, "Version 1", V1),
        "v2": _row(tenant, user, "Version 2", V2),
        "restated": _row(tenant, user, "Restated", RESTATED),
        "v3": _row(tenant, user, "Already", QUERY),
        "wrapped": _row(tenant, user, "Wrapped", {"query": QUERY}),
        "params": _row(tenant, user, "With params", WITH_PARAMS),
    }


def test_the_migration_dry_run_writes_nothing(user, tenant):
    rows = _rows(user, tenant)
    text, registered = _convert(tenant)
    for key, spec in (("v1", V1), ("v2", V2), ("restated", RESTATED), ("wrapped", {"query": QUERY})):
        rows[key].refresh_from_db()
        assert rows[key].spec == spec
    assert not WorkspaceScreen.objects.filter(is_shared=True).exists()
    registered.assert_not_called()
    assert text.splitlines()[-1] == "Dry run: would convert 4; already version 3: 1; unlisted: 3."


def test_the_migration_rewrites_each_convertible_screen_and_names_the_rest(user, tenant, settings):
    rows = _rows(user, tenant)
    text, registered = _convert(tenant, "--apply")
    expected = {"v1": V1_AS_V3, "v2": V2_AS_V3, "restated": RESTATED, "v3": QUERY, "wrapped": QUERY,
                "params": WITH_PARAMS}
    for key, spec in expected.items():
        rows[key].refresh_from_db()
        assert rows[key].spec == spec, key
    assert list(rows["v1"].spec["fields"]) == ["ticker", "close", "rs_rating"]
    team = WorkspaceScreen.objects.get(is_shared=True)
    assert (team.tenant_id, team.owner_user_id, team.name, team.description, team.spec) == (
        tenant.pk, None, "Old team screen", "Kept from Studio", V2_AS_V3)
    assert sorted(((c.args[0], c.args[1]) for c in registered.call_args_list), key=str) == sorted(
        [(rows["v1"].id, V1_AS_V3), (rows["v2"].id, V2_AS_V3), (rows["wrapped"].id, QUERY), (team.id, V2_AS_V3)],
        key=str)
    lines = text.splitlines()
    assert f"unlisted   {rows['restated'].id}  Restated: {RESTATED_REASON}" in lines
    holds = "It holds parameters or definitions, which a screen can't."
    assert f"unlisted   {rows['params'].id}  With params: {holds}" in lines
    assert f"unlisted   shared:8  Old restated (shared): {RESTATED_REASON}" in lines
    assert lines[-1] == "Converted 4; already version 3: 1; unlisted: 3."

    again, registered_again = _convert(tenant, "--apply")
    assert again.splitlines()[-1] == "Converted 0; already version 3: 5; unlisted: 3."
    registered_again.assert_not_called()
    assert WorkspaceScreen.objects.filter(is_shared=True).count() == 1


def test_the_migration_needs_the_workspace_for_shared_screens(user, tenant):
    from django.core.management.base import CommandError

    with pytest.raises(CommandError, match="No workspace with id"):
        call_command("convert_saved_screens", "--tenant", "999999", stdout=StringIO())


# --- The built-in screens through MCP ---------------------------------------------------------------------------

class _Result:
    def __init__(self, columns, rows):
        self.column_names, self.result_rows = columns, rows


class _Client:
    """The members query answers three rows of the query's own fields; the count query answers 120."""

    def __init__(self, fields):
        self.fields, self.calls = fields, []

    def query(self, sql, parameters=None, settings=None):
        self.calls.append(sql)
        if sql.startswith("SELECT count() FROM ("):
            return _Result(["count()"], [(120,)])
        return _Result(self.fields, [tuple([ticker] + [None] * (len(self.fields) - 1))
                                     for ticker in ("AAA", "BBB", "CCC")])

    def close(self):
        pass


def test_the_presets_are_the_built_in_screens_with_their_version_3_queries(user, tenant):
    from sigmarail.features.template_catalog import get_template

    from apps.sigmarail_bridge.graphql import Query

    info = SimpleNamespace(context=SimpleNamespace(user=user))
    with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=tenant):
        presets = Query.resolve_sigmarail_screen_presets(None, info, tenant_id="t")["presets"]
    assert {p["id"] for p in presets} == PACKAGED_SCREEN_IDS
    (leaders,) = [p for p in presets if p["id"] == "leaders"]
    assert leaders == {"id": "leaders", "title": "Leaders", "description": "Relative strength rating at least 80 and overall score at least 70, priced at least $5 (adjusted).",
                       "status": "active", "query": get_template("leaders")["body"]}


def test_a_preset_runs_its_version_3_query(user, tenant):
    from sigmarail.features.template_catalog import get_template

    from apps.sigmarail_bridge.graphql import Query

    info = SimpleNamespace(context=SimpleNamespace(user=user))
    query = get_template("canslim_template")["body"]
    client = _Client(list(query["fields"]))
    with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=tenant), \
            patch("apps.sigmarail_bridge.query_preview._screen_query_client", return_value=client):
        out = Query.resolve_sigmarail_screen_preset_preview(
            None, info, as_of="2026-12-04", tenant_id="t", limit=2, preset="canslim")
        retired = Query.resolve_sigmarail_screen_preset_preview(
            None, info, as_of="2026-12-04", tenant_id="t", preset="vcp_tight")
        retired_alias = Query.resolve_sigmarail_screen_preset_preview(
            None, info, as_of="2026-12-04", tenant_id="t", preset="fair_value")
        unknown = Query.resolve_sigmarail_screen_preset_preview(
            None, info, as_of="2026-12-04", tenant_id="t", preset="no_such_screen")
    assert out["preset"] == "canslim_template"
    assert out["query"] == query
    assert (out["as_of"], out["count"], out["total"]) == ("2026-12-04", 3, 120)
    assert [row["ticker"] for row in out["rows"]] == ["AAA", "BBB"]
    assert retired == {
        "error": "The built-in screen 'vcp_tight' was retired because it can't be written as a strategy's Universe "
                 "query. GetSigmaRailScreenPresets lists the screens you can use.",
        "code": "invalid_screen_preset",
    }
    assert retired_alias["error"].startswith("The built-in screen 'fair_value' was retired because")
    assert unknown == {
        "error": "There is no built-in screen named 'no_such_screen'. GetSigmaRailScreenPresets lists the built-in "
                 "screens and their ids.",
        "code": "invalid_screen_preset",
    }
