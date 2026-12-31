"""Saving, editing and running shared strategy documents (strategy-editing design, section 7.2).

ADR 0026: one document per strategy, a base hash on every save, operations by rule ID, a
history of saves, and runs, optimizations and deployments that keep their own copy.
ADR 0027: a save needs only a valid outline; running needs zero diagnostics.
"""

import copy
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
from django.db import connection
from graphql_relay import to_global_id
from rest_framework.test import APIClient

from apps.sigmarail_bridge import strategy_store
from apps.sigmarail_bridge.graphql import Mutation, Query
from apps.sigmarail_bridge.models import (
    StrategyRevision,
    WorkspaceBacktestReference,
    WorkspaceDeploymentReference,
    WorkspaceOptimizerReference,
    WorkspaceStrategyReference,
)

from .test_promotion_gate import PROMOTED
from .v3_examples import at_the_open, example

pytestmark = pytest.mark.django_db

STATED_COSTS = {"commission_per_share": 0.005, "commission_minimum": 1.0, "slippage_bps": 5.0}
LEADERS = "liquid-rs-leaders"


def _client(user, tenant, tenant_membership_factory):
    tenant_membership_factory(user=user, tenant=tenant)
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _headers(tenant):
    return {"HTTP_X_TENANT_ID": to_global_id("TenantType", tenant.id)}


def _post(client, tenant, path, body):
    return client.post(path, body, format="json", **_headers(tenant))


def _save(client, tenant, document, expected_hash=None, ir_id="leaders", title="Leaders"):
    body = {"ir_id": ir_id, "title": title, "spec": document}
    if expected_hash is not None:
        body["expected_hash"] = expected_hash
    return _post(client, tenant, "/api/backtests/specs", body)


def _label(slot, rule, value):
    return {"op": "set_rule", "slot": slot, "rule": rule, "field": "label", "value": value}


# --- saving -----------------------------------------------------------------------------------

def test_create_needs_no_hash_and_an_update_needs_the_current_one(user, tenant, tenant_membership_factory):
    client = _client(user, tenant, tenant_membership_factory)
    document = example(LEADERS)
    created = _save(client, tenant, document)
    assert created.status_code == 201, created.json()
    first_hash = created.json()["ir_content_hash"]
    assert first_hash == strategy_store.content_hash(document)
    assert created.json()["runnable"] is True and created.json()["diagnostics"] == []
    assert set(created.json()["rules"]) >= {"alpha.rule.a1", "portfolio.rule.p1"}

    changed = copy.deepcopy(document)
    changed["name"] = "Leaders, renamed"
    missing = _save(client, tenant, changed)
    assert missing.status_code == 409
    assert missing.json()["code"] == "hash_required" and missing.json()["current_hash"] == first_hash

    stale = _save(client, tenant, changed, expected_hash="0" * 64)
    assert stale.status_code == 409
    assert stale.json()["code"] == "conflict" and stale.json()["current_hash"] == first_hash

    ok = _save(client, tenant, changed, expected_hash=first_hash)
    assert ok.status_code == 200, ok.json()
    reference = WorkspaceStrategyReference.objects.get(ir_id="leaders")
    assert reference.spec == changed and reference.mutation_type == "edit"
    assert ok.json()["ir_content_hash"] == reference.content_hash != first_hash


def test_a_new_id_with_an_expected_hash_is_a_conflict(user, tenant, tenant_membership_factory):
    client = _client(user, tenant, tenant_membership_factory)
    response = _save(client, tenant, example(LEADERS), expected_hash="a" * 64)
    assert response.status_code == 409 and response.json()["code"] == "conflict"
    assert not WorkspaceStrategyReference.objects.filter(ir_id="leaders").exists()


def test_a_save_never_creates_a_versioned_copy(user, tenant, tenant_membership_factory):
    """ADR 0026 rule 2: a strategy with runs is updated in place; the run keeps its own copy."""
    client = _client(user, tenant, tenant_membership_factory)
    document = example(LEADERS)
    first = _save(client, tenant, document).json()
    WorkspaceBacktestReference.objects.create(
        tenant=tenant, created_by=user, ir_id="leaders", job_id="run-1", run_id="run-1",
        strategy_content_hash=first["ir_content_hash"], strategy_snapshot=document, status="done",
    )
    changed = copy.deepcopy(document)
    changed["name"] = "Leaders 2"
    response = _save(client, tenant, changed, expected_hash=first["ir_content_hash"])

    assert response.status_code == 200 and response.json()["ir_id"] == "leaders"
    assert list(WorkspaceStrategyReference.objects.values_list("ir_id", flat=True)) == ["leaders"]
    assert WorkspaceBacktestReference.objects.get(job_id="run-1").strategy_snapshot == document


def test_each_save_writes_one_revision_and_an_unchanged_save_writes_none(user, tenant, tenant_membership_factory):
    client = _client(user, tenant, tenant_membership_factory)
    document = example(LEADERS)
    first = _save(client, tenant, document).json()
    again = _save(client, tenant, document, expected_hash=first["ir_content_hash"])
    assert again.status_code == 200
    client.cookies["token"] = "browser-session"
    changed = copy.deepcopy(document)
    changed["name"] = "From the browser"
    _save(client, tenant, changed, expected_hash=first["ir_content_hash"])

    revisions = list(StrategyRevision.objects.order_by("created_at"))
    assert [(r.source, r.document["name"]) for r in revisions] == [("api", document["name"]),
                                                                     ("studio", "From the browser")]
    assert all(r.user_id == user.id and r.tenant_id == tenant.id for r in revisions)
    assert revisions[-1].content_hash == WorkspaceStrategyReference.objects.get(ir_id="leaders").content_hash


def test_an_example_missing_an_action_saves_as_not_runnable(user, tenant, tenant_membership_factory):
    client = _client(user, tenant, tenant_membership_factory)
    document = example(LEADERS)
    rule = document["portfolio"]["rules"][0]
    rule["then"] = []
    response = _save(client, tenant, document)

    assert response.status_code == 201
    assert response.json()["runnable"] is False
    assert [d["rule_id"] for d in response.json()["diagnostics"]] == [rule["id"]]


def test_a_legacy_strategy_is_read_only(user, tenant, tenant_membership_factory):
    """ADR 0025 rule 3: a stored schema 2 strategy can't be overwritten with a new document."""
    client = _client(user, tenant, tenant_membership_factory)
    WorkspaceStrategyReference.objects.create(
        tenant=tenant, owner_user=user, created_by=user, ir_id="leaders", spec={"SchemaVersion": 2},
        spec_schema_version=2, content_hash="c" * 64, synced=True,
    )
    response = _save(client, tenant, example(LEADERS), expected_hash="c" * 64)
    assert response.status_code == 409 and response.json()["code"] == "legacy_read_only"
    edit = _post(client, tenant, "/api/backtests/specs/leaders/edit",
                 {"expected_hash": "c" * 64, "operations": [{"op": "set_name", "value": "x"}]})
    assert edit.status_code == 409 and edit.json()["code"] == "legacy_read_only"
    assert WorkspaceStrategyReference.objects.get(ir_id="leaders").spec == {"SchemaVersion": 2}


def test_another_workspace_or_member_cannot_save_over_a_strategy(
    user, user_factory, tenant, tenant_factory, tenant_membership_factory
):
    client = _client(user, tenant, tenant_membership_factory)
    first = _save(client, tenant, example(LEADERS)).json()
    colleague = user_factory()
    other_client = _client(colleague, tenant, tenant_membership_factory)
    hidden = _save(other_client, tenant, example(LEADERS), expected_hash=first["ir_content_hash"])
    assert hidden.status_code == 404
    elsewhere = tenant_factory()
    stranger_client = _client(colleague, elsewhere, tenant_membership_factory)
    foreign = _save(stranger_client, elsewhere, example(LEADERS), expected_hash=first["ir_content_hash"])
    assert (foreign.status_code, foreign.json()) == (409, {
        "code": "conflict", "detail": "This strategy ID is already owned by another workspace."})
    assert StrategyRevision.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_the_row_lock_makes_a_concurrent_save_conflict(user, tenant, tenant_membership_factory):
    """A save that waits on another's lock re-reads the hash after it commits, and gets 409."""
    client = _client(user, tenant, tenant_membership_factory)
    document = example(LEADERS)
    base_hash = _save(client, tenant, document).json()["ir_content_hash"]
    winner = copy.deepcopy(document)
    winner["name"] = "Winner"
    loser = copy.deepcopy(document)
    loser["name"] = "Loser"
    holding, release, results = threading.Event(), threading.Event(), {}

    def first():
        from django.db import transaction

        try:
            with transaction.atomic():
                reference = WorkspaceStrategyReference.objects.select_for_update().get(ir_id="leaders")
                holding.set()
                release.wait(10)
                reference.spec = winner
                reference.content_hash = strategy_store.content_hash(winner)
                reference.save()
        finally:
            connection.close()

    def second():
        try:
            results["second"] = _save(client, tenant, loser, expected_hash=base_hash)
        finally:
            connection.close()

    a = threading.Thread(target=first)
    a.start()
    assert holding.wait(10)
    b = threading.Thread(target=second)
    b.start()
    time.sleep(0.5)  # the second save is now blocked on the row lock
    assert b.is_alive()
    release.set()
    a.join(10)
    b.join(10)

    assert results["second"].status_code == 409
    assert results["second"].json()["current_hash"] == strategy_store.content_hash(winner)
    assert WorkspaceStrategyReference.objects.get(ir_id="leaders").spec["name"] == "Winner"


def test_detail_and_head_report_the_last_save(user, tenant, tenant_membership_factory):
    client = _client(user, tenant, tenant_membership_factory)
    saved = _save(client, tenant, example(LEADERS)).json()
    detail = client.get("/api/backtests/specs/leaders", **_headers(tenant)).json()
    head = client.get("/api/backtests/specs/leaders/head", **_headers(tenant)).json()

    for body in (detail, head):
        assert body["last_saved"]["source"] == "api"
        assert body["last_saved"]["user"]["id"] == str(user.pk)
        assert body["last_saved"]["content_hash"] == saved["ir_content_hash"]


def _key_orders(value, path=""):
    """Every object's keys in order, by path, so a reordered object anywhere is caught."""
    if isinstance(value, dict):
        yield path, list(value)
        for key, item in value.items():
            yield from _key_orders(item, f"{path}/{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _key_orders(item, f"{path}/{index}")


def test_a_saved_document_reads_back_in_its_authored_order(user, tenant, tenant_membership_factory):
    """#837: the universe's fields are its result columns, in the author's order. jsonb reorders
    object keys (shortest first), so the document is stored as json."""
    client = _client(user, tenant, tenant_membership_factory)
    document = example(LEADERS)
    fields = document["universe"]["query"]["fields"]
    document["universe"]["query"]["fields"] = {key: fields[key] for key in reversed(list(fields))}
    assert list(document["universe"]["query"]["fields"])[0] == "price_above_sma200d"  # longest key first
    saved = _save(client, tenant, document)
    assert saved.status_code == 201, saved.json()

    reference = WorkspaceStrategyReference.objects.get(ir_id="leaders")
    revision = StrategyRevision.objects.get(strategy=reference)
    detail = client.get("/api/backtests/specs/leaders", **_headers(tenant)).json()
    for stored in (reference.spec, revision.document, detail["spec"]):
        assert json.dumps(stored) == json.dumps(document)
        assert list(_key_orders(stored)) == list(_key_orders(document))


def test_a_whole_float_saves_as_an_int_and_hashes_like_it(user, tenant, tenant_membership_factory):
    """#828: JSON clients send 4 for 4.0, so a save stores one form and the hash doesn't depend on
    which client saved it."""
    client = _client(user, tenant, tenant_membership_factory)
    as_ints = example(LEADERS)
    as_floats = copy.deepcopy(as_ints)
    as_floats["params"]["max_names"]["value"] = 10.0
    as_floats["params"]["max_names"]["max"] = 20.0

    saved = _save(client, tenant, as_floats)
    assert saved.status_code == 201, saved.json()
    assert saved.json()["ir_content_hash"] == strategy_store.content_hash(as_ints)
    reference = WorkspaceStrategyReference.objects.get(ir_id="leaders")
    assert json.dumps(reference.spec) == json.dumps(as_ints)
    assert isinstance(reference.spec["params"]["max_names"]["value"], int)
    assert strategy_store.whole_numbers({"a": [1.0, 0.5, True, {"b": -3.0}]}) == {"a": [1, 0.5, True, {"b": -3}]}


# --- editing ----------------------------------------------------------------------------------

def test_an_edit_applies_operations_and_records_them(user, tenant, tenant_membership_factory):
    client = _client(user, tenant, tenant_membership_factory)
    first = _save(client, tenant, example(LEADERS)).json()
    operations = [_label("alpha", "a1", "Long the leaders"),
                  {"op": "set_allocation", "field": "max_positions", "value": {"type": "lit", "value": 7}}]
    response = _post(client, tenant, "/api/backtests/specs/leaders/edit",
                     {"expected_hash": first["ir_content_hash"], "operations": operations})

    assert response.status_code == 200, response.json()
    body = response.json()
    assert body["touched"] == ["alpha.rule.a1", "portfolio.allocation.max_positions"]
    reference = WorkspaceStrategyReference.objects.get(ir_id="leaders")
    assert body["ir_content_hash"] == reference.content_hash
    assert reference.spec["alpha"]["rules"][0]["label"] == "Long the leaders"
    assert reference.spec["portfolio"]["allocation"]["max_positions"] == {"type": "lit", "value": 7}
    assert body["runnable"] is True and "alpha.rule.a1" in body["rules"]
    revision = reference.revisions.order_by("-created_at").first()
    assert revision.source == "api" and revision.operations == operations


def _titles(client, tenant):
    """The title in the strategy list and in the saved strategy, as the MCP tools read them."""
    query = """query($t: ID!) {
      sigmarailStrategySavedSpecs(tenantId: $t)
      sigmarailStrategySavedSpec(tenantId: $t, irId: "leaders")
    }"""
    data = _graphql(client, query, {"t": to_global_id("TenantType", tenant.id)}).json()["data"]
    return [row["title"] for row in data["sigmarailStrategySavedSpecs"]["specs"]], data["sigmarailStrategySavedSpec"]["title"]


def test_an_edit_that_changes_the_name_stores_it_as_the_title(user, tenant, tenant_membership_factory):
    client = _client(user, tenant, tenant_membership_factory)
    first = _save(client, tenant, example(LEADERS), title="Leaders").json()["ir_content_hash"]
    assert _titles(client, tenant) == (["Leaders"], "Leaders")

    edited = _edit(client, tenant, [{"op": "set_name", "value": "Strong leaders"}], first)

    assert edited["ok"] is True, edited
    assert _titles(client, tenant) == (["Strong leaders"], "Strong leaders")
    reference = WorkspaceStrategyReference.objects.get(ir_id="leaders")
    assert reference.spec["name"] == "Strong leaders"
    assert [r.title for r in StrategyRevision.objects.order_by("created_at")] == ["Leaders", "Strong leaders"]


def test_an_edit_that_keeps_the_name_leaves_a_title_that_differs_from_it(user, tenant, tenant_membership_factory):
    client = _client(user, tenant, tenant_membership_factory)
    current = _save(client, tenant, example(LEADERS), title="Leaders").json()["ir_content_hash"]
    same_name = {"op": "set_name", "value": "Liquid relative-strength leaders"}

    for label, operations in (("one", [_label("alpha", "a1", "one")]), ("two", [same_name, _label("alpha", "a1", "two")])):
        edited = _edit(client, tenant, operations, current)
        assert edited["ok"] is True, edited
        current = edited["irContentHash"]
        reference = WorkspaceStrategyReference.objects.get(ir_id="leaders")
        assert (reference.title, reference.spec["name"], reference.spec["alpha"]["rules"][0]["label"]) == (
            "Leaders", "Liquid relative-strength leaders", label)

    # A blank name is no title: the edit saves it in the document and the title stays.
    blank = _edit(client, tenant, [{"op": "set_name", "value": " "}], current)
    assert blank["ok"] is True, blank
    reference = WorkspaceStrategyReference.objects.get(ir_id="leaders")
    assert (reference.title, reference.spec["name"]) == ("Leaders", " ")


def test_a_name_too_long_for_a_title_is_refused_by_the_edit_and_the_trial(user, tenant, tenant_membership_factory):
    client = _client(user, tenant, tenant_membership_factory)
    first = _save(client, tenant, example(LEADERS)).json()["ir_content_hash"]
    before = _stored()
    too_long = [{"op": "set_name", "value": "n" * 256}]
    text = ("A strategy name longer than 255 characters can't be saved, and one longer than 200 can't be backtested. "
            "Shorten it to 200 or fewer and send the change again.")
    refusal = {"ok": False, "code": "invalid_request", "message": text}

    assert _try(client, tenant, too_long, irId="leaders", expectedHash=first) == refusal
    assert _edit(client, tenant, too_long, first) == refusal
    rest = _post(client, tenant, "/api/backtests/specs/leaders/edit", {"expected_hash": first, "operations": too_long})
    assert (rest.status_code, rest.json()) == (400, {"code": "invalid_request", "detail": text})
    assert _stored() == before

    longest = [{"op": "set_name", "value": "n" * 255}]
    assert _try(client, tenant, longest, irId="leaders", expectedHash=first)["ok"] is True
    saved = _edit(client, tenant, longest, first)
    assert (saved["ok"], saved["runnable"]) == (True, False)
    assert WorkspaceStrategyReference.objects.get(ir_id="leaders").title == "n" * 255
    shorter = _edit(client, tenant, [{"op": "set_name", "value": "n" * 200}], saved["irContentHash"])
    assert (shorter["ok"], shorter["runnable"]) == (True, True)


def test_a_title_has_no_spaces_around_the_new_name(user, tenant, tenant_membership_factory):
    client = _client(user, tenant, tenant_membership_factory)
    first = _save(client, tenant, example(LEADERS)).json()["ir_content_hash"]

    edited = _edit(client, tenant, [{"op": "set_name", "value": "  Strong leaders "}], first)

    assert edited["ok"] is True, edited
    reference = WorkspaceStrategyReference.objects.get(ir_id="leaders")
    assert (reference.title, reference.spec["name"]) == ("Strong leaders", "  Strong leaders ")


def test_an_edit_against_a_stale_hash_is_a_conflict(user, tenant, tenant_membership_factory):
    client = _client(user, tenant, tenant_membership_factory)
    first = _save(client, tenant, example(LEADERS)).json()
    response = _post(client, tenant, "/api/backtests/specs/leaders/edit",
                     {"expected_hash": "f" * 64, "operations": [_label("alpha", "a1", "x")]})
    assert response.status_code == 409
    assert response.json()["code"] == "conflict" and response.json()["current_hash"] == first["ir_content_hash"]


def test_a_failing_operation_leaves_the_document_unchanged(user, tenant, tenant_membership_factory):
    client = _client(user, tenant, tenant_membership_factory)
    document = example(LEADERS)
    first = _save(client, tenant, document).json()
    response = _post(client, tenant, "/api/backtests/specs/leaders/edit", {
        "expected_hash": first["ir_content_hash"],
        "operations": [_label("alpha", "a1", "applied first"),
                       {"op": "remove_rule", "slot": "alpha", "rule": "no_such_rule"}],
    })

    assert response.status_code == 400
    assert response.json()["code"] == "invalid_edit"
    assert response.json()["index"] == 1 and response.json()["reason"] == "unknown_rule"
    reference = WorkspaceStrategyReference.objects.get(ir_id="leaders")
    assert reference.spec == document and reference.content_hash == first["ir_content_hash"]
    assert StrategyRevision.objects.count() == 1


def test_a_row_saved_without_a_hash_is_edited_with_the_hash_clients_are_shown(
    user, tenant, tenant_membership_factory
):
    client = _client(user, tenant, tenant_membership_factory)
    document = example(LEADERS)
    WorkspaceStrategyReference.objects.create(
        tenant=tenant, owner_user=user, created_by=user, ir_id="leaders", title="Leaders", spec=document,
        spec_schema_version=3, synced=True,
    )
    shown = client.get("/api/backtests/specs/leaders/head", **_headers(tenant)).json()["ir_content_hash"]
    response = _post(client, tenant, "/api/backtests/specs/leaders/edit",
                     {"expected_hash": shown, "operations": [_label("alpha", "a1", "x")]})
    assert response.status_code == 200, response.json()


# --- admission --------------------------------------------------------------------------------

def _not_runnable(user, tenant):
    document = example(LEADERS)
    document["execution"]["rules"] = []
    return WorkspaceStrategyReference.objects.create(
        tenant=tenant, owner_user=user, created_by=user, ir_id="incomplete", title="Incomplete",
        spec=document, spec_schema_version=3, content_hash=strategy_store.content_hash(document), synced=True,
    )


def test_a_backtest_of_a_non_runnable_strategy_is_refused_before_any_record(user, tenant, tenant_membership_factory):
    client = _client(user, tenant, tenant_membership_factory)
    _not_runnable(user, tenant)
    response = _post(client, tenant, "/api/backtests/jobs", {
        "ir_id": "incomplete", "start_date": "2024-12-02", "end_date": "2024-12-05",
        "cost_assumptions": STATED_COSTS, "extra_env": {"initial-cash": "100000", "benchmark": "SPY"},
    })
    assert response.status_code == 400 and response.json()["code"] == "invalid_strategy_document"
    assert not WorkspaceBacktestReference.objects.exists()


def test_a_look_back_beside_a_rating_is_saved_unchanged_and_its_backtest_is_refused(
    user, tenant, tenant_membership_factory
):
    """ADR 0080 rule 5 (#1360): the save keeps the document and names the problem; no run starts."""
    client = _client(user, tenant, tenant_membership_factory)
    document = example(LEADERS)
    close = {"type": "ref", "ns": "row", "field": "close"}
    document["universe"]["query"]["fields"] |= {
        "earlier": {"type": "lag", "of": close, "sessions": {"type": "lit", "value": 5}},
        "picked": {"type": "ref", "ns": "row", "field": "accumulation_distribution_rating"},
    }
    saved = _save(client, tenant, document)
    assert saved.status_code == 201, saved.json()
    assert WorkspaceStrategyReference.objects.get(ir_id="leaders").spec == document
    assert [(d["code"], d["path"]) for d in saved.json()["diagnostics"]] == [
        ("unsupported_look_back", "universe.query.fields.picked")]
    assert saved.json()["runnable"] is False

    response = _post(client, tenant, "/api/backtests/jobs", {
        "ir_id": "leaders", "start_date": "2024-12-02", "end_date": "2024-12-05",
        "cost_assumptions": STATED_COSTS, "extra_env": {"initial-cash": "100000", "benchmark": "SPY"},
    })
    assert response.status_code == 400 and response.json()["code"] == "invalid_strategy_document"
    assert response.json()["diagnostics"] == saved.json()["diagnostics"]
    assert not WorkspaceBacktestReference.objects.exists()


def test_an_optimization_of_a_non_runnable_strategy_is_refused_before_forwarding(
    user, tenant, tenant_membership_factory
):
    client = _client(user, tenant, tenant_membership_factory)
    _not_runnable(user, tenant)
    with patch("apps.sigmarail_bridge.views.dispatch_api_request") as upstream:
        response = _post(client, tenant, "/api/backtests/optimize", {
            "base_ir_id": "incomplete", "param_x_name": "max_names", "param_x_values": [5, 10],
            "start_date": "2025-01-01", "end_date": "2026-01-01",
        })
    assert response.status_code == 400 and response.json()["code"] == "invalid_strategy_document"
    upstream.assert_not_called()
    assert not WorkspaceOptimizerReference.objects.exists()


def test_an_optimization_of_a_schema_2_strategy_is_refused_before_forwarding(
    user, tenant, tenant_membership_factory
):
    """ADR 0025, #1007: a schema 2 base strategy can only fail at run time, so it is refused."""
    client = _client(user, tenant, tenant_membership_factory)
    WorkspaceStrategyReference.objects.create(
        tenant=tenant, owner_user=user, created_by=user, ir_id="legacy", title="Legacy",
        spec={"SchemaVersion": 2}, spec_schema_version=2, content_hash="d" * 64, synced=True,
    )
    with patch("apps.sigmarail_bridge.views.dispatch_api_request") as upstream:
        response = _post(client, tenant, "/api/backtests/optimize", {
            "base_ir_id": "legacy", "param_x_name": "max_names", "param_x_values": [5, 10],
            "start_date": "2025-01-01", "end_date": "2026-01-01",
        })
    assert response.status_code == 400 and response.json()["code"] == "schema_2_retired"
    upstream.assert_not_called()
    assert not WorkspaceOptimizerReference.objects.exists()


def test_an_optimization_keeps_a_copy_of_its_base_document(user, tenant, tenant_membership_factory):
    client = _client(user, tenant, tenant_membership_factory)
    document = example(LEADERS)
    saved = _save(client, tenant, document, ir_id="base").json()
    upstream_response = httpx.Response(
        201, request=httpx.Request("POST", "http://studio-api.internal:8001/api/backtests/optimize"),
        json={"session_id": "session-1", "base_ir_id": "base", "jobs": []},
    )
    with patch("apps.sigmarail_bridge.views.dispatch_api_request", return_value=upstream_response):
        response = _post(client, tenant, "/api/backtests/optimize", {
            "base_ir_id": "base", "param_x_name": "max_names", "param_x_values": [5, 10],
            "start_date": "2025-01-01", "end_date": "2026-01-01",
        })
    assert response.status_code == 201, response.json()
    optimizer = WorkspaceOptimizerReference.objects.get(session_id="session-1")
    assert optimizer.strategy_snapshot == document
    assert optimizer.base_strategy_content_hash == saved["ir_content_hash"]


def _deploy(client, tenant, body):
    def register(method, url, *, content, **kwargs):
        payload = json.loads(content)
        return httpx.Response(201, request=httpx.Request("POST", url),
                              json={"deployment_id": payload["deployment_id"], "ir_id": payload["ir_id"]})

    with patch("apps.sigmarail_bridge.views.dispatch_api_request", side_effect=register) as upstream:
        response = _post(client, tenant, "/api/live/deployments", body)
    return response, upstream


def test_a_deployment_uses_its_approval_runs_copy_after_the_strategy_changed(
    user, tenant, tenant_membership_factory
):
    client = _client(user, tenant, tenant_membership_factory)
    document = at_the_open(example(LEADERS))  # live runs Trade at the open only
    first = _save(client, tenant, document).json()
    WorkspaceBacktestReference.objects.create(
        tenant=tenant, created_by=user, ir_id="leaders", job_id="approval", run_id="approval",
        strategy_content_hash=first["ir_content_hash"], strategy_snapshot=document, status="done",
    )
    edited = _post(client, tenant, "/api/backtests/specs/leaders/edit",
                   {"expected_hash": first["ir_content_hash"], "operations": [_label("alpha", "a1", "changed")]})
    assert edited.status_code == 200

    # A version 3 deployment is gated and registered by the bridge (#616), not forwarded to Studio.
    clickhouse = SimpleNamespace(
        query=lambda sql, parameters=None: SimpleNamespace(
            column_names=["run_id", "ir_id", "ir_content_hash"],
            result_rows=[("approval", "leaders", first["ir_content_hash"])],
        ),
        insert=lambda *args, **kwargs: None,
        close=lambda: None,
    )
    with (
        patch("apps.sigmarail_bridge.promotion_gate._clickhouse_client", return_value=clickhouse),
        patch("apps.sigmarail_bridge.promotion_gate._backtest_report", return_value={}),
        # The 0036/0037 sign-off stores (#904) say the run may be promoted; the gate fails closed.
        patch("apps.sigmarail_bridge.promotion_records.load", return_value=PROMOTED),
    ):
        response, upstream = _deploy(client, tenant, {
            "ir_id": "leaders", "approval_backtest_run_id": "approval",
            "starting_cash": "100000", "account_type": "cash",
        })

    assert response.status_code == 201, response.json()
    upstream.assert_not_called()
    deployment = WorkspaceDeploymentReference.objects.get(deployment_id=response.json()["deployment_id"])
    assert deployment.strategy_snapshot == document
    assert deployment.strategy_content_hash == first["ir_content_hash"]
    assert response.json()["promotion_gate"]["ir_content_hash"] == first["ir_content_hash"]
    assert "strategy_snapshot" not in deployment.configuration


@pytest.mark.parametrize("run_id, code, http", [("", "approval_run_required", 400),
                                                ("other-strategy-run", "approval_run_mismatch", 409)])
def test_a_deployment_needs_an_approval_run_of_the_same_strategy(
    user, tenant, tenant_membership_factory, run_id, code, http
):
    client = _client(user, tenant, tenant_membership_factory)
    _save(client, tenant, example(LEADERS))
    WorkspaceBacktestReference.objects.create(
        tenant=tenant, created_by=user, ir_id="something-else", job_id="other-strategy-run",
        run_id="other-strategy-run", strategy_snapshot=example(LEADERS), status="done",
    )
    response, upstream = _deploy(client, tenant, {"ir_id": "leaders", "approval_backtest_run_id": run_id})
    assert response.status_code == http and response.json()["code"] == code
    upstream.assert_not_called()
    assert not WorkspaceDeploymentReference.objects.exists()


# --- GraphQL / MCP ----------------------------------------------------------------------------

def _graphql(client, query, variables, **headers):
    return client.post("/api/graphql/", {"query": query, "variables": variables}, format="json", **headers)


EDIT = """
  mutation Edit($tenantId: ID!, $irId: String!, $expectedHash: String!, $operations: GenericScalar!) {
    sigmarailEditStrategy(tenantId: $tenantId, irId: $irId, expectedHash: $expectedHash, operations: $operations)
  }
"""


def test_mcp_edits_record_source_mcp_whatever_the_client_sends(user, tenant, tenant_membership_factory):
    client = _client(user, tenant, tenant_membership_factory)
    first = _save(client, tenant, example(LEADERS)).json()
    client.cookies["token"] = "looks-like-a-browser"
    response = _graphql(client, EDIT, {
        "tenantId": to_global_id("TenantType", tenant.id), "irId": "leaders",
        "expectedHash": first["ir_content_hash"], "operations": [_label("alpha", "a1", "agent")],
    }, HTTP_X_SIGMARAIL_SOURCE="studio", HTTP_X_SOURCE="studio")

    payload = response.json()["data"]["sigmarailEditStrategy"]
    assert payload["ok"] is True, payload
    assert payload["touched"] == ["alpha.rule.a1"]
    assert payload["irContentHash"] == WorkspaceStrategyReference.objects.get(ir_id="leaders").content_hash
    assert payload["lastSaved"]["source"] == "mcp"
    assert StrategyRevision.objects.order_by("-created_at").first().source == "mcp"


def _requirements(exit_exists):
    """The buy-and-hold example's results (ADR 0086), with ``exit_exists`` as given."""
    return [
        {"id": "stop_acted_on", "met": True, "paths": []},
        {"id": "cooldown_read", "met": True, "paths": []},
        {"id": "holdings_sizing_read", "met": True, "paths": ["portfolio.rules[id=p1]"]},
        {"id": "exit_exists", **exit_exists},
        {"id": "candidate_order_set", "met": True, "paths": ["portfolio.allocation.order_by"]},
    ]


NO_EXIT = _requirements({"met": False, "paths": ["risk"]})
WITH_EXIT = _requirements({"met": True, "paths": ["portfolio.rules[id=p2].then[0]"]})
ADD_EXIT = {"op": "add_rule", "slot": "portfolio", "after": "p1", "rule": {
    "id": "p2", "label": "Sell it all", "when": {"type": "ref", "ns": "pos", "field": "is_open"},
    "then": [{"type": "exit"}]}}


def test_studio_saves_and_edits_return_the_requirements(user, tenant, tenant_membership_factory):
    """ADR 0086: the results are the new document's, and one that isn't met never blocks."""
    client = _client(user, tenant, tenant_membership_factory)
    saved = _save(client, tenant, example("spy-buy-and-hold")).json()
    assert saved["requirements"] == NO_EXIT
    assert saved["runnable"] is True and saved["diagnostics"] == []

    edited = _post(client, tenant, "/api/backtests/specs/leaders/edit",
                   {"expected_hash": saved["ir_content_hash"], "operations": [ADD_EXIT]}).json()
    assert edited["requirements"] == WITH_EXIT


def test_mcp_saves_and_edits_return_the_requirements(user, tenant, tenant_membership_factory):
    client = _client(user, tenant, tenant_membership_factory)
    info = SimpleNamespace(context=SimpleNamespace(user=user))
    with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=tenant):
        saved = Mutation.resolve_sigmarail_save_strategy(
            None, info, "t", "leaders", "Leaders", example("spy-buy-and-hold"))
    assert saved["requirements"] == NO_EXIT
    assert saved["runnable"] is True and saved["diagnostics"] == []

    response = _graphql(client, EDIT, {
        "tenantId": to_global_id("TenantType", tenant.id), "irId": "leaders",
        "expectedHash": saved["irContentHash"], "operations": [ADD_EXIT],
    })
    assert response.json()["data"]["sigmarailEditStrategy"]["requirements"] == WITH_EXIT


def test_mcp_edit_conflict_returns_the_current_hash(user, tenant, tenant_membership_factory):
    client = _client(user, tenant, tenant_membership_factory)
    first = _save(client, tenant, example(LEADERS)).json()
    response = _graphql(client, EDIT, {
        "tenantId": to_global_id("TenantType", tenant.id), "irId": "leaders",
        "expectedHash": "1" * 64, "operations": [_label("alpha", "a1", "agent")],
    })
    payload = response.json()["data"]["sigmarailEditStrategy"]
    assert payload == {"ok": False, "code": "conflict", "message": payload["message"],
                       "currentHash": first["ir_content_hash"]}


def test_a_tenant_cannot_edit_another_tenants_strategy(
    user, user_factory, tenant, tenant_factory, tenant_membership_factory
):
    client = _client(user, tenant, tenant_membership_factory)
    first = _save(client, tenant, example(LEADERS)).json()
    stranger, elsewhere = user_factory(), tenant_factory()
    stranger_client = _client(stranger, elsewhere, tenant_membership_factory)
    response = _graphql(stranger_client, EDIT, {
        "tenantId": to_global_id("TenantType", elsewhere.id), "irId": "leaders",
        "expectedHash": first["ir_content_hash"], "operations": [_label("alpha", "a1", "stranger")],
    })
    payload = response.json()["data"]["sigmarailEditStrategy"]
    assert payload["ok"] is False and "currentHash" not in payload
    assert WorkspaceStrategyReference.objects.get(ir_id="leaders").content_hash == first["ir_content_hash"]


def test_mcp_save_requires_the_hash_for_an_existing_strategy(user, tenant):
    info = SimpleNamespace(context=SimpleNamespace(user=user))
    document = example(LEADERS)
    with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=tenant):
        created = Mutation.resolve_sigmarail_save_strategy(None, info, "t", "leaders", "Leaders", document)
        again = Mutation.resolve_sigmarail_save_strategy(None, info, "t", "leaders", "Leaders", document)
        same = Mutation.resolve_sigmarail_save_strategy(None, info, "t", "leaders", "Leaders", document,
                                                        expected_hash=created["irContentHash"])
    assert created["ok"] is True and created["created"] is True
    assert again == {"ok": False, "code": "hash_required", "message": again["message"],
                     "currentHash": created["irContentHash"]}
    assert same["ok"] is True and same["written"] is False
    assert [r.source for r in StrategyRevision.objects.all()] == ["mcp"]


def test_saved_strategy_query_includes_hash_and_last_save(user, tenant):
    info = SimpleNamespace(context=SimpleNamespace(user=user))
    with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=tenant):
        saved = Mutation.resolve_sigmarail_save_strategy(None, info, "t", "leaders", "Leaders", example(LEADERS))
        record = Query.resolve_sigmarail_strategy_saved_spec(None, info, "leaders", "t")
    assert record["ir_content_hash"] == saved["irContentHash"]
    assert record["last_saved"]["source"] == "mcp"


def test_authoring_query_returns_the_spec_authoring_document(user, tenant):
    """The Spec's authoring document, with the mkt and regime fields, the guide (#450) and each decide
    value's decision timeline (ADR 0101 rule 6) added."""
    from sigmarail_spec.authoring_v3 import v3_authoring
    from sigmarail_spec.decision_timeline import decision_timeline
    from sigmarail_spec.document import DECIDE_VALUES

    info = SimpleNamespace(context=SimpleNamespace(user=user))
    with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=tenant):
        served = Query.resolve_sigmarail_strategy_authoring(None, info, "t")
    spec = v3_authoring()
    assert {k: v for k, v in served.items() if k not in ("fields", "guide", "decision_timeline")} == {
        k: v for k, v in spec.items() if k != "fields"}
    assert served["fields"][: len(spec["fields"])] == spec["fields"]
    assert served["decision_timeline"] == {decide: decision_timeline(decide) for decide in DECIDE_VALUES}


def test_the_mcp_allowlist_and_operations_include_the_edit_tool():
    mcp = Path(__file__).resolve().parents[4] / "mcp-server"
    if not mcp.is_dir():
        pytest.skip("the MCP server package is not in this checkout")
    allowlist = (mcp / "mutation-allowlist.txt").read_text().split()
    assert "EditSigmaRailStrategy" in allowlist
    operation = (mcp / "operations" / "edit-sigmarail-strategy.graphql").read_text()
    assert "mutation EditSigmaRailStrategy(" in operation and "sigmarailEditStrategy(" in operation
    assert "query GetSigmaRailStrategyAuthoring(" in (
        mcp / "operations" / "get-sigmarail-strategy-authoring.graphql").read_text()



# --- the trial edit (#1480) --------------------------------------------------------------------

A1_SAYS = ("when Relative strength rating (percentile 0-100) is at least parameter min_rs and "
           "Close above the 200-day moving average (yes/no): emit an up insight for 1 sessions")
NARROWER = {"op": "set_allocation", "field": "max_weight", "value": {"type": "lit", "value": 0.08}}
NOT_RUN = "The trial was not run, because "
EXIT_EXISTS = (
    "This strategy has no written exit: no rule has an exit, a partial exit, a target written as the number 0 or a "
    "stop attached to a buy. Any other Portfolio target can still trim a holding or close it. The strategy places no "
    "order for a holding that no rule changes. For buy and hold, nothing needs to change. To add an exit, use a "
    "Portfolio rule that exits, a Risk rule that sells, or an attached stop in Execution."
)


def _trial_operation():
    path = Path(__file__).resolve().parents[4] / "mcp-server" / "operations" / "try-sigmarail-strategy-edit.graphql"
    if not path.parent.is_dir():
        pytest.skip("the MCP server package is not in this checkout")
    return path.read_text(encoding="utf-8")


def _try(client, tenant, operations, **variables):
    """The MCP tool's own operation file, run through the API."""
    variables |= {"tenantId": to_global_id("TenantType", tenant.id), "operations": operations}
    body = _graphql(client, _trial_operation(), variables).json()
    assert "errors" not in body, body
    return body["data"]["sigmarailStrategyTryEdit"]


def _edit(client, tenant, operations, expected_hash, ir_id="leaders"):
    return _graphql(client, EDIT, {
        "tenantId": to_global_id("TenantType", tenant.id), "irId": ir_id, "expectedHash": expected_hash,
        "operations": operations,
    }).json()["data"]["sigmarailEditStrategy"]


def _stored():
    """Everything a trial must leave alone: each strategy's document and hash, and the history."""
    return ([(r.ir_id, r.content_hash, r.spec, r.title) for r in WorkspaceStrategyReference.objects.order_by("ir_id")],
            [(r.content_hash, r.source) for r in StrategyRevision.objects.order_by("created_at")])


def _validated(client, tenant, document):
    query = "query($t: ID!, $d: GenericScalar!) { sigmarailStrategyValidate(tenantId: $t, document: $d) }"
    variables = {"t": to_global_id("TenantType", tenant.id), "d": document}
    return _graphql(client, query, variables).json()["data"]["sigmarailStrategyValidate"]


def _without_text(requirements):
    return [{key: value for key, value in requirement.items() if key != "text"} for requirement in requirements]


def test_a_trial_lists_each_change_and_saves_nothing(user, tenant, tenant_membership_factory):
    client = _client(user, tenant, tenant_membership_factory)
    first = _save(client, tenant, example(LEADERS)).json()
    before = _stored()
    a1 = example(LEADERS)["alpha"]["rules"][0]
    operations = [_label("alpha", "a1", "agent"), NARROWER]

    trial = _try(client, tenant, operations, irId="leaders", expectedHash=first["ir_content_hash"])

    assert _stored() == before and len(before[1]) == 1
    assert set(trial) == {"ok", "saved", "name", "base_hash", "after_hash", "operations", "changes", "checks_before",
                          "checks_after"}
    assert (trial["ok"], trial["saved"]) == (True, False)
    assert trial["name"] == "Liquid relative-strength leaders"
    assert trial["base_hash"] == first["ir_content_hash"]
    assert trial["operations"] == operations
    assert trial["changes"] == [
        {"item": "alpha.rule.a1", "change": "changed", "before": a1, "after": {**a1, "label": "agent"},
         "described": [{"path": "alpha.rule.a1", "before": A1_SAYS, "after": A1_SAYS}],
         "title": "agent", "unit": None, "display": None, "operation_indexes": [0]},
        # Largest position: the stored values stay fractions; display says a person reads them as percent.
        {"item": "portfolio.allocation.max_weight", "change": "changed",
         "before": {"type": "lit", "value": 0.1}, "after": {"type": "lit", "value": 0.08},
         "described": [{"path": "portfolio.allocation.max_weight", "before": "0.1", "after": "0.08"}],
         "title": "Largest position", "unit": "share of equity: 0.25 = 25%", "display": "percent_of_equity",
         "operation_indexes": [1]},
    ]


def test_a_trial_and_the_edit_that_follows_give_the_same_hash_checks_and_document(
    user, tenant, tenant_membership_factory
):
    client = _client(user, tenant, tenant_membership_factory)
    first = _save(client, tenant, example("spy-buy-and-hold")).json()
    # 4.0 is stored as 4 (#828): the trial's hash must be the hash of what the edit stores.
    operations = [ADD_EXIT, {"op": "set_param", "name": "sessions", "value": {"type": "number", "value": 4.0}}]

    trial = _try(client, tenant, operations, irId="leaders", expectedHash=first["ir_content_hash"],
                 includeDocument=True)
    edited = _edit(client, tenant, operations, trial["base_hash"])

    reference = WorkspaceStrategyReference.objects.get(ir_id="leaders")
    assert edited["ok"] is True
    assert trial["after_hash"] == edited["irContentHash"] == reference.content_hash != first["ir_content_hash"]
    assert trial["document"] == reference.spec
    assert trial["document"]["params"]["sessions"] == {"type": "number", "value": 4}
    assert trial["checks_after"]["diagnostics"] == edited["diagnostics"] == []
    assert trial["checks_after"]["runnable"] is edited["runnable"] is True
    assert _without_text(trial["checks_before"]["requirements"]) == NO_EXIT
    assert _without_text(trial["checks_after"]["requirements"]) == edited["requirements"] == WITH_EXIT
    assert [c["item"] for c in trial["changes"]] == ["params.sessions", "portfolio.rule.p2"]
    # The edit's touched also names the rule order, which an added rule lengthens; the trial lists a
    # change of order only when rules that were already there change places.
    assert edited["touched"] == ["params.sessions", "portfolio.order", "portfolio.rule.p2"]
    assert [c["operation_indexes"] for c in trial["changes"]] == [[1], [0]]


def test_a_trials_checks_are_validates_with_each_requirements_text(user, tenant, tenant_membership_factory):
    client = _client(user, tenant, tenant_membership_factory)
    first = _save(client, tenant, example("spy-buy-and-hold")).json()
    trial = _try(client, tenant, [ADD_EXIT], irId="leaders", expectedHash=first["ir_content_hash"],
                 includeDocument=True)
    for checks, document in ((trial["checks_before"], example("spy-buy-and-hold")),
                             (trial["checks_after"], trial["document"])):
        validated = _validated(client, tenant, document)
        assert set(checks) == {"runnable", "diagnostics", "requirements"}
        assert checks["runnable"] is validated["runnable"] is True
        assert checks["diagnostics"] == validated["diagnostics"]
        assert _without_text(checks["requirements"]) == validated["requirements"]
    exit_exists = trial["checks_before"]["requirements"][3]
    assert exit_exists == {"id": "exit_exists", "met": False, "paths": ["risk"], "text": EXIT_EXISTS}


def test_a_trial_that_breaks_the_strategy_says_so_in_checks_after(user, tenant, tenant_membership_factory):
    client = _client(user, tenant, tenant_membership_factory)
    first = _save(client, tenant, example(LEADERS)).json()
    trial = _try(client, tenant, [{"op": "remove_rule", "slot": "execution", "rule": "e1"}], irId="leaders",
                 expectedHash=first["ir_content_hash"], includeDocument=True)
    assert trial["ok"] is True and trial["checks_before"] == {**trial["checks_before"], "runnable": True,
                                                              "diagnostics": []}
    assert trial["checks_after"]["runnable"] is False
    assert trial["checks_after"]["diagnostics"] == _validated(client, tenant, trial["document"])["diagnostics"] != []
    assert [(c["item"], c["change"], c["operation_indexes"]) for c in trial["changes"]] == [
        ("execution.rule.e1", "removed", [0])]


def test_the_document_comes_only_when_asked_and_no_change_is_an_empty_list(user, tenant, tenant_membership_factory):
    client = _client(user, tenant, tenant_membership_factory)
    first = _save(client, tenant, example(LEADERS)).json()
    same = [{"op": "set_name", "value": "Liquid relative-strength leaders"}]
    trial = _try(client, tenant, same, irId="leaders", expectedHash=first["ir_content_hash"])
    assert "document" not in trial
    assert trial["changes"] == []
    assert trial["after_hash"] == trial["base_hash"] == first["ir_content_hash"]
    asked = _try(client, tenant, same, irId="leaders", expectedHash=first["ir_content_hash"], includeDocument=True)
    assert asked["document"] == WorkspaceStrategyReference.objects.get(ir_id="leaders").spec


def test_a_trial_on_a_document_that_was_never_saved(user, tenant, tenant_membership_factory):
    from sigmarail_spec.edits import blank_document

    client = _client(user, tenant, tenant_membership_factory)
    trial = _try(client, tenant, [{"op": "set_name", "value": "Mine"}], document=blank_document(),
                 includeDocument=True)
    assert (trial["ok"], trial["saved"], trial["base_hash"]) == (True, False, None)
    assert trial["name"] == "Untitled strategy"
    assert trial["changes"] == [{"item": "name", "change": "changed", "before": "Untitled strategy", "after": "Mine",
                                 "described": [], "title": "Strategy name", "unit": None, "display": None,
                                 "operation_indexes": [0]}]
    assert trial["document"] == {**blank_document(), "name": "Mine"}
    assert trial["after_hash"] == strategy_store.content_hash(trial["document"])
    before = trial["checks_before"]
    assert set(before) == {"runnable", "diagnostics", "requirements"}
    assert before["runnable"] is False
    assert before["diagnostics"] == _validated(client, tenant, blank_document())["diagnostics"] != []
    # A blank document has no rule to break the first three, and neither an exit nor a candidate order.
    assert _without_text(before["requirements"]) == [
        {"id": "stop_acted_on", "met": True, "paths": []},
        {"id": "cooldown_read", "met": True, "paths": []},
        {"id": "holdings_sizing_read", "met": True, "paths": []},
        {"id": "exit_exists", "met": False, "paths": ["risk"]},
        {"id": "candidate_order_set", "met": False, "paths": ["portfolio.allocation.order_by"]},
    ]
    assert before["requirements"][3]["text"] == EXIT_EXISTS
    # A whole number written as 4.0 is stored as 4 (#828), which is not a change to list.
    floated = {**blank_document(), "params": {"sessions": {"type": "number", "value": 4.0}}}
    assert _try(client, tenant, [{"op": "set_name", "value": "Untitled strategy"}], document=floated)["changes"] == []
    assert _stored() == ([], [])


def test_a_trial_names_the_operations_that_add_and_move_rules_as_its_description_says(
        user, tenant, tenant_membership_factory):
    client = _client(user, tenant, tenant_membership_factory)
    document = example(LEADERS)
    exits, enters = (rule["label"] for rule in document["portfolio"]["rules"])
    assert (exits, enters) == ("Exit leaders that lost leadership", "Enter at an equal weight")
    trims = {**document["portfolio"]["rules"][0], "id": "p0", "label": "Trim"}
    second = {**document["alpha"]["rules"][0], "id": "a2", "label": "Second"}

    def add(slot, rule):
        return {"op": "add_rule", "slot": slot, "after": None, "rule": rule}

    def move(slot, rule, after):
        return {"op": "move_rule", "slot": slot, "rule": rule, "after": after}

    def answer(operations):
        trial = _try(client, tenant, operations, document=document)
        # A rule's first line is the rule itself, which other tests pin; the rest is what is checked here.
        return {c["item"]: (c["operation_indexes"], c["described"][1:] if ".rule." in c["item"] else c["described"])
                for c in trial["changes"]}

    # On the rule's entry, if it has one, and on the rule order, if the rule is in the slot on both sides.
    # The added rule's second line is the slot's order after the change.
    assert answer([add("portfolio", trims), move("portfolio", "p0", "p2"), move("portfolio", "p2", None)]) == {
        "portfolio.rule.p0": ([0, 1], [{"path": "portfolio.order", "before": None,
                                        "after": f"{enters}, then {exits}, then Trim"}]),
        "portfolio.order": ([2], [{"path": "portfolio.order", "before": f"{exits}, then {enters}",
                                   "after": f"{enters}, then {exits}, then Trim"}])}
    # If neither lists it, on every rule added to that slot: a1 is unchanged and no rule order is listed.
    assert answer([add("alpha", second), move("alpha", "a1", "a2")]) == {
        "alpha.rule.a2": ([0, 1], [{"path": "alpha.order", "before": None, "after": (
            "Second, then Long while rated high enough and above the 200-day average")}])}
    # No second line for a rule added to a slot that then holds no other rule.
    assert answer([{"op": "remove_rule", "slot": "alpha", "rule": "a1"}, add("alpha", second)]) == {
        "alpha.rule.a1": ([0], []), "alpha.rule.a2": ([1], [])}


def test_a_trial_is_refused_as_the_edit_is_and_writes_nothing(
    user, user_factory, tenant, tenant_factory, tenant_membership_factory
):
    client = _client(user, tenant, tenant_membership_factory)
    first = _save(client, tenant, example(LEADERS)).json()["ir_content_hash"]
    WorkspaceStrategyReference.objects.create(
        tenant=tenant, owner_user=user, created_by=user, ir_id="old", spec={"SchemaVersion": 2},
        spec_schema_version=2, content_hash="c" * 64, synced=True,
    )
    before = _stored()
    change = [_label("alpha", "a1", "agent")]
    colleague = user_factory()
    colleague_client = _client(colleague, tenant, tenant_membership_factory)
    elsewhere = tenant_factory()
    stranger_client = _client(user_factory(), elsewhere, tenant_membership_factory)

    def both(who, where, operations, expected_hash, ir_id="leaders"):
        """The trial's refusal, after checking the edit refuses with the same code and extras."""
        trial = _try(who, where, operations, irId=ir_id, expectedHash=expected_hash)
        edit = _edit(who, where, operations, expected_hash, ir_id)
        assert trial["ok"] is edit["ok"] is False
        assert {k: v for k, v in trial.items() if k != "message"} == {k: v for k, v in edit.items() if k != "message"}
        return trial, edit["message"]

    stale, edits_text = both(client, tenant, change, "1" * 64)
    assert stale == {"ok": False, "code": "conflict", "currentHash": first,
                     "message": "The strategy changed since it was read; re-read it and apply the change again."}
    assert stale["message"] == edits_text

    missing = _try(client, tenant, change, irId="leaders")
    assert missing == {"ok": False, "code": "hash_required", "currentHash": first, "message": (
        NOT_RUN + "trying operations on a saved strategy needs expectedHash. Send the ir_content_hash that "
        "GetSigmaRailSavedStrategy returns.")}

    hidden, edits_text = both(colleague_client, tenant, change, first)
    assert hidden == {"ok": False, "code": "not_found", "message": "Strategy spec not found."}
    assert hidden["message"] == edits_text
    absent, _ = both(client, tenant, change, first, ir_id="no-such-strategy")
    assert absent == hidden

    # In another workspace the trial and the edit answer as the read does, and as they do for no
    # strategy at all, with or without the right hash.
    saved_query = "query($t: ID!) { sigmarailStrategySavedSpec(tenantId: $t, irId: \"leaders\") }"
    read = _graphql(stranger_client, saved_query, {"t": to_global_id("TenantType", elsewhere.id)}).json()
    assert read["data"]["sigmarailStrategySavedSpec"] == {"error": "Strategy spec not found.", "code": "not_found"}
    for expected_hash in (first, "1" * 64, None):
        assert _try(stranger_client, elsewhere, change, irId="leaders", expectedHash=expected_hash) == absent
    assert _try(stranger_client, elsewhere, change, irId="no-such-strategy", expectedHash=first) == absent
    for expected_hash in (first, "1" * 64):
        assert _edit(stranger_client, elsewhere, change, expected_hash) == absent
    assert _edit(stranger_client, elsewhere, change, first, ir_id="no-such-strategy") == absent
    rest = _post(stranger_client, elsewhere, "/api/backtests/specs/leaders/edit",
                 {"expected_hash": first, "operations": change})
    assert (rest.status_code, rest.json()) == (404, {"code": "not_found", "detail": "Strategy spec not found."})

    legacy, _ = both(client, tenant, change, "c" * 64, ir_id="old")
    assert legacy == {"ok": False, "code": "legacy_read_only", "message": (
        NOT_RUN + "this strategy is in the older format and only version 3 strategies can be tried. It can still be "
        "read with GetSigmaRailSavedStrategy.")}

    bad = [change[0], {"op": "remove_rule", "slot": "alpha", "rule": "nope"}]
    refused, edits_text = both(client, tenant, bad, first)
    assert refused == {"ok": False, "code": "invalid_edit", "index": 1, "reason": "unknown_rule",
                       "message": refused["message"]}
    assert refused["message"] == edits_text and "nope" in refused["message"]
    empty, edits_text = both(client, tenant, [], first)
    assert empty == {"ok": False, "code": "invalid_edit", "index": None,
                     "message": "operations must be a non-empty list"}

    assert _stored() == before

    WorkspaceStrategyReference.objects.filter(ir_id="leaders").update(is_shared=True)
    before = _stored()
    shared, _ = both(colleague_client, tenant, change, first)
    assert shared == {"ok": False, "code": "strategy_shared_read_only", "message": (
        NOT_RUN + "a shared strategy can't be edited. To try the change, send the strategy's document as document; "
        "to keep the result, save it under a new irId with SaveSigmaRailStrategy.")}
    assert _stored() == before


def test_a_trial_needs_exactly_one_base_and_a_readable_version_3_document(user, tenant, tenant_membership_factory):
    client = _client(user, tenant, tenant_membership_factory)
    first = _save(client, tenant, example(LEADERS)).json()["ir_content_hash"]
    before = _stored()
    change = [_label("alpha", "a1", "agent")]
    one_base = {"ok": False, "code": "invalid_request", "message": (
        NOT_RUN + "it needs exactly one strategy to start from. Send irId with expectedHash for a saved strategy, or "
        "document for one that isn't saved, and not both.")}

    assert _try(client, tenant, change) == one_base
    assert _try(client, tenant, change, irId="leaders", expectedHash=first, document=example(LEADERS)) == one_base
    assert _try(client, tenant, change, irId="leaders", document=example(LEADERS)) == one_base
    # A hash with a document and no irId has its own sentence: there is no saved strategy to check it against.
    assert _try(client, tenant, change, expectedHash=first, document=example(LEADERS)) == {
        "ok": False, "code": "invalid_request", "message": (
            NOT_RUN + "expectedHash was sent with document. A document is compared with no saved strategy, so there "
            "is no hash to check. Send document alone, or send irId with expectedHash to try a saved strategy.")}

    assert _try(client, tenant, change, document={"SchemaVersion": 2}) == {
        "ok": False, "code": "unsupported_version", "message": (
            NOT_RUN + "this document is not a version 3 strategy and only version 3 strategies can be tried. Send a "
            "document with kind sigmarail.strategy and version 3.")}

    no_slots = {"kind": "sigmarail.strategy", "version": 3}
    outline = _try(client, tenant, change, document=no_slots)
    assert outline["code"] == "invalid_outline"
    assert outline["message"] == (NOT_RUN + "the document can't be read as a strategy: name: name is required. "
                                  "Correct the document and send it again.")
    assert outline["diagnostics"][0] == {"code": "invalid_outline", "path": "name", "message": "name is required"}
    assert outline["diagnostics"] == _validated(client, tenant, no_slots)["diagnostics"]
    assert len(outline["diagnostics"]) > 1

    not_an_object = _try(client, tenant, change, document=["a", "list"])
    assert not_an_object == {"ok": False, "code": "invalid_outline", "message": (
        NOT_RUN + "the document can't be read as a strategy: $: a strategy document must be a JSON object. Correct "
        "the document and send it again."), "diagnostics": not_an_object["diagnostics"]}
    assert [d["path"] for d in not_an_object["diagnostics"]] == ["$"]

    bad = _try(client, tenant, [{"op": "remove_rule", "slot": "alpha", "rule": "nope"}], document=example(LEADERS))
    assert (bad["code"], bad["index"], bad["reason"]) == ("invalid_edit", 0, "unknown_rule")
    assert _stored() == before


def test_the_trial_is_a_read_tool_and_the_edit_tool_points_to_it():
    mcp = Path(__file__).resolve().parents[4] / "mcp-server"
    if not mcp.is_dir():
        pytest.skip("the MCP server package is not in this checkout")
    operation = _trial_operation()
    assert "\nquery TrySigmaRailStrategyEdit(" in operation and "sigmarailStrategyTryEdit(" in operation
    assert "TrySigmaRailStrategyEdit" not in (mcp / "mutation-allowlist.txt").read_text()
    edit = (mcp / "operations" / "edit-sigmarail-strategy.graphql").read_text()
    comment = [line for line in edit.splitlines() if line.startswith("#")]
    assert comment[-1] == ("# To see what operations would do before saving them, send them to "
                           "TrySigmaRailStrategyEdit first.")
    sentence = ("Before you save a change, try it with TrySigmaRailStrategyEdit, show the person what would change, "
                "and tell them that nothing is saved until they ask.")
    assert sentence in (mcp / "docker-entrypoint.sh").read_text()
    from apps.sigmarail_bridge import authoring_guide

    assert authoring_guide.guide()["trying"] == sentence



def test_a_param_named_order_can_be_edited_and_tried(user, tenant, tenant_membership_factory):
    """A param may be named order; it is not a slot's rule order, whatever its stored value is."""
    client = _client(user, tenant, tenant_membership_factory)
    first = _save(client, tenant, {**example(LEADERS), "params": {**example(LEADERS)["params"], "order": 5}}).json()
    number = {"type": "number", "value": 5}
    operations = [{"op": "set_param", "name": "order", "value": number}]

    trial = _try(client, tenant, operations, irId="leaders", expectedHash=first["ir_content_hash"])
    assert [(c["item"], c["change"], c["before"], c["after"], c["operation_indexes"]) for c in trial["changes"]] == [
        ("params.order", "changed", 5, number, [0])]

    edited = _edit(client, tenant, operations, first["ir_content_hash"])
    assert (edited["ok"], edited["touched"]) == (True, ["params.order"])
    assert edited["irContentHash"] == trial["after_hash"]
    assert WorkspaceStrategyReference.objects.get(ir_id="leaders").spec["params"]["order"] == number



def test_a_trial_on_a_strategy_stored_with_a_whole_float_lists_only_what_the_operations_change(
    user, tenant, tenant_membership_factory
):
    """A row stored before #828 can hold 80.0. An edit stores 80, which no operation asked for and
    which reads the same, so the trial compares against the document as a save would store it."""
    client = _client(user, tenant, tenant_membership_factory)
    _save(client, tenant, example(LEADERS))
    older = example(LEADERS)
    older["params"]["min_rs"]["value"] = 80.0
    stored_hash = strategy_store.content_hash(older)
    WorkspaceStrategyReference.objects.filter(ir_id="leaders").update(spec=older, content_hash=stored_hash)
    assert WorkspaceStrategyReference.objects.get(ir_id="leaders").spec["params"]["min_rs"]["value"] == 80.0
    assert isinstance(WorkspaceStrategyReference.objects.get(ir_id="leaders").spec["params"]["min_rs"]["value"], float)
    before = _stored()

    trial = _try(client, tenant, [_label("alpha", "a1", "agent")], irId="leaders", expectedHash=stored_hash)
    assert [(c["item"], c["change"], c["operation_indexes"]) for c in trial["changes"]] == [
        ("alpha.rule.a1", "changed", [0])]
    assert all(c["operation_indexes"] for c in trial["changes"])
    assert trial["base_hash"] == stored_hash  # the hash the edit checks against, not the hash of 80

    # Operations that change nothing list nothing, yet the hash moves: the edit stores 80.
    same = [{"op": "set_param", "name": "max_names", "value": {"type": "number", "value": 10, "min": 5, "max": 20}}]
    nothing = _try(client, tenant, same, irId="leaders", expectedHash=stored_hash)
    assert nothing["changes"] == []
    assert nothing["base_hash"] == stored_hash
    assert nothing["after_hash"] == strategy_store.content_hash(example(LEADERS)) != stored_hash
    assert _stored() == before

    edited = _edit(client, tenant, same, stored_hash)
    assert (edited["ok"], edited["touched"], edited["irContentHash"]) == (True, [], nothing["after_hash"])
    row = WorkspaceStrategyReference.objects.get(ir_id="leaders")
    assert row.spec == example(LEADERS) and isinstance(row.spec["params"]["min_rs"]["value"], int)
    assert [(r.content_hash, r.source) for r in StrategyRevision.objects.order_by("created_at")][1:] == [
        (nothing["after_hash"], "mcp")]


# --- migration 0012 ---------------------------------------------------------------------------

@pytest.mark.django_db(transaction=True)
def test_migration_0012_backfills_one_import_revision_per_v3_strategy(user, tenant):
    from django.db.migrations.executor import MigrationExecutor

    executor = MigrationExecutor(connection)
    before = [("sigmarail_bridge", "0011_strategy_revision_hashes")]
    after = [("sigmarail_bridge", "0012_strategy_revisions")]
    executor.migrate(before)
    old = executor.loader.project_state(before).apps.get_model("sigmarail_bridge", "WorkspaceStrategyReference")
    document = example(LEADERS)
    old.objects.create(tenant_id=tenant.id, owner_user_id=user.id, ir_id="v3", title="V3", spec=document,
                       spec_schema_version=3, content_hash=strategy_store.content_hash(document), synced=True)
    old.objects.create(tenant_id=tenant.id, owner_user_id=user.id, ir_id="legacy", title="Legacy",
                       spec={"SchemaVersion": 2}, spec_schema_version=2, content_hash="c" * 64, synced=True)

    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate(after)
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate(executor.loader.graph.leaf_nodes())

    revisions = list(StrategyRevision.objects.all())
    assert [(r.strategy.ir_id, r.source, r.user_id) for r in revisions] == [("v3", "import", user.id)]
    strategy = WorkspaceStrategyReference.objects.get(ir_id="v3")
    assert revisions[0].content_hash == strategy.content_hash
    assert revisions[0].created_at == strategy.updated_at
