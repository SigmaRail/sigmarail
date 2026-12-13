"""The backend registers stored-screen masks (ADR 0051 rule 5, #339), on synthetic rows."""

import copy
import logging
from io import StringIO
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.core.management import call_command
from graphql_relay import to_global_id
from rest_framework.test import APIClient

from apps.sigmarail_bridge import stored_screens
from apps.sigmarail_bridge.models import WorkspaceBacktestReference, WorkspaceScreen, WorkspaceStrategyReference

from .v3_examples import example

pytestmark = pytest.mark.django_db

STATED_COSTS = {"commission_per_share": 0.005, "commission_minimum": 1.0, "slippage_bps": 5.0}


def _query(min_rs):
    return {"type": "query", "version": 3, "from": "screener",
            "fields": {"t": {"type": "ref", "ns": "row", "field": "ticker"}},
            "where": {"type": "gte", "left": {"type": "ref", "ns": "row", "field": "rs_rating"},
                      "right": {"type": "lit", "value": min_rs}},
            "order_by": [{"expr": {"type": "ref", "ns": "row", "field": "rs_rating"}, "direction": "desc"}],
            "limit": {"type": "lit", "value": 25}}


SCHEMA_2_SCREEN = {"from": "daily_screener", "filters": [], "limit": 50}


class _Store:
    """ScreenStore's registration calls, recorded as (action, hash, ref, run)."""

    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    def register(self, query, *, ref, run=False, defs=None, params=None):
        if self.fail:
            raise RuntimeError("Code: 210. Connection refused")
        self.calls.append(("register", stored_screens.screen_hash_of(query, defs, params), ref, run))

    def unreference(self, screen_hash_, ref):
        self.calls.append(("release", screen_hash_, ref, False))


@pytest.fixture
def store(settings):
    """Registration enabled, against a recording store instead of ClickHouse."""
    settings.SIGMARAIL_CLICKHOUSE_ENABLED = True
    recorder = _Store()

    class _Registrar:
        def __init__(self, given=None):
            pass

        def __enter__(self):
            return recorder

        def __exit__(self, *exc):
            return False

    with patch.object(stored_screens, "_Registrar", _Registrar):
        yield recorder


def _client(user, tenant, tenant_membership_factory):
    tenant_membership_factory(user=user, tenant=tenant)
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _call(client, method, tenant, path, body=None):
    return getattr(client, method)(path, body, format="json", HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id))


def test_only_version_3_queries_count_as_v3_screens():
    q = _query(80)
    assert stored_screens.screen_query(q) == (q, None, None)
    # A screen is a bare query (ADR 0113 rule 1); convert_saved_screens unwraps a stored holder.
    assert stored_screens.screen_query({"query": q}) is None
    assert stored_screens.screen_query({"query": q, "params": {"min_rs": 80}, "defs": {}}) is None
    assert stored_screens.screen_query(SCHEMA_2_SCREEN) is None
    assert stored_screens.screen_query({**q, "version": 2}) is None
    assert stored_screens.screen_query(None) is None


def test_a_v3_screen_is_registered_on_save_moved_on_update_and_released_on_delete(
    user, tenant, tenant_membership_factory, store
):
    client = _client(user, tenant, tenant_membership_factory)
    created = _call(client, "post", tenant, "/api/screens/saved", {"name": "Leaders", "spec": _query(80)})
    assert created.status_code == 201, created.json()
    ref = f"screen:{created.json()['id']}"
    first, second = stored_screens.screen_hash_of(_query(80)), stored_screens.screen_hash_of(_query(90))
    assert store.calls == [("register", first, ref, False)]

    store.calls.clear()
    updated = _call(client, "put", tenant, f"/api/screens/saved/{created.json()['id']}",
                    {"name": "Leaders", "spec": _query(90)})
    assert updated.status_code == 200, updated.json()
    assert store.calls == [("register", second, ref, False), ("release", first, ref, False)]

    store.calls.clear()
    _call(client, "put", tenant, f"/api/screens/saved/{created.json()['id']}", {"name": "Renamed", "spec": _query(90)})
    assert store.calls == [("register", second, ref, False)], "the same mask: nothing released"

    store.calls.clear()
    deleted = _call(client, "delete", tenant, f"/api/screens/saved/{created.json()['id']}")
    assert deleted.status_code == 204
    assert store.calls == [("release", second, ref, False)]


def test_a_schema_2_screen_is_refused_and_never_registered(user, tenant, tenant_membership_factory, store):
    client = _client(user, tenant, tenant_membership_factory)
    created = _call(client, "post", tenant, "/api/screens/saved", {"name": "Old", "spec": SCHEMA_2_SCREEN})
    assert created.status_code == 400 and created.json()["code"] == "invalid_universe_query"
    assert store.calls == []


def test_each_strategy_revision_is_registered_and_the_previous_one_released(
    user, tenant, tenant_membership_factory, store
):
    client = _client(user, tenant, tenant_membership_factory)
    document = example("liquid-rs-leaders")
    first = _call(client, "post", tenant, "/api/backtests/specs", {"ir_id": "leaders", "title": "Leaders", "spec": document})
    assert first.status_code in (200, 201), first.json()
    h1 = first.json()["ir_content_hash"]
    mask = store.calls[0][1]
    assert store.calls == [("register", mask, f"strategy:leaders@{h1}", False)]

    store.calls.clear()
    edited = copy.deepcopy(document)
    edited["params"]["min_rs"]["value"] = 90
    second = _call(client, "post", tenant, "/api/backtests/specs",
                   {"ir_id": "leaders", "title": "Leaders", "spec": edited, "expected_hash": h1})
    assert second.status_code in (200, 201), second.json()
    h2 = second.json()["ir_content_hash"]
    assert h2 != h1
    (registered, released) = store.calls
    assert registered[0] == "register" and registered[2:] == (f"strategy:leaders@{h2}", False)
    assert released == ("release", mask, f"strategy:leaders@{h1}", False), "the old revision's ref is released"

    store.calls.clear()
    _call(client, "post", tenant, "/api/backtests/specs",
          {"ir_id": "leaders", "title": "Leaders", "spec": edited, "expected_hash": h2})
    assert store.calls == [], "an unchanged save writes no revision and registers nothing"


def test_a_v3_run_registers_its_revision_for_good(user, tenant, tenant_membership_factory, store):
    client = _client(user, tenant, tenant_membership_factory)
    document = example("liquid-rs-leaders")
    WorkspaceStrategyReference.objects.create(
        tenant=tenant, owner_user=user, created_by=user, ir_id="leaders", spec=document,
        spec_schema_version=3, content_hash="e" * 64, synced=True,
    )
    response = _call(client, "post", tenant, "/api/backtests/jobs", {
        "ir_id": "leaders", "start_date": "2024-12-02", "end_date": "2024-12-05",
        "cost_assumptions": STATED_COSTS, "extra_env": {"initial-cash": "100000", "benchmark": "SPY"},
    })
    assert response.status_code == 202, response.json()
    assert [(c[0], c[2], c[3]) for c in store.calls] == [("register", f"strategy:leaders@{'e' * 64}", True)]


def test_a_clickhouse_failure_never_fails_the_save(user, tenant, tenant_membership_factory, store, caplog):
    store.fail = True
    client = _client(user, tenant, tenant_membership_factory)
    with caplog.at_level(logging.ERROR, logger="apps.sigmarail_bridge.stored_screens"):
        created = _call(client, "post", tenant, "/api/screens/saved", {"name": "Leaders", "spec": _query(80)})
    assert created.status_code == 201
    assert WorkspaceScreen.objects.filter(name="Leaders").exists()
    assert "register_stored_screens" in caplog.text


def test_nothing_is_registered_while_clickhouse_is_disabled(user, tenant, tenant_membership_factory, settings):
    settings.SIGMARAIL_CLICKHOUSE_ENABLED = False
    client = _client(user, tenant, tenant_membership_factory)
    with patch.object(stored_screens, "_Registrar", side_effect=AssertionError("no ClickHouse")):
        created = _call(client, "post", tenant, "/api/screens/saved", {"name": "Leaders", "spec": _query(80)})
    assert created.status_code == 201


def test_the_one_time_command_registers_every_existing_reference(user, tenant):
    leaders = example("liquid-rs-leaders")
    screen = WorkspaceScreen.objects.create(tenant=tenant, owner_user=user, created_by=user, name="V3", spec=_query(80))
    WorkspaceScreen.objects.create(tenant=tenant, owner_user=user, created_by=user, name="Old", spec=SCHEMA_2_SCREEN)
    WorkspaceStrategyReference.objects.create(
        tenant=tenant, owner_user=user, created_by=user, ir_id="leaders", spec=leaders,
        spec_schema_version=3, content_hash="a" * 64, synced=True,
    )
    WorkspaceStrategyReference.objects.create(
        tenant=tenant, owner_user=user, created_by=user, ir_id="legacy", spec={"SchemaVersion": 2},
        spec_schema_version=2, content_hash="b" * 64, synced=True,
    )
    WorkspaceBacktestReference.objects.create(
        tenant=tenant, created_by=user, ir_id="leaders", job_id="run-1", run_id="run-1",
        strategy_content_hash="c" * 64, strategy_snapshot=leaders, status="done",
    )
    expected = [
        ("register", stored_screens.screen_hash_of(_query(80)), f"screen:{screen.id}", False),
        ("register", None, f"strategy:leaders@{'a' * 64}", False),
        ("register", None, f"strategy:leaders@{'c' * 64}", True),
    ]

    out = StringIO()
    with patch("sigmarail.screen_store.ScreenStore") as real:
        call_command("register_stored_screens", "--dry-run", stdout=out)
    real.assert_not_called()
    assert "would register 3 reference(s) over 2 mask(s)" in out.getvalue()
    assert "skipped 1: screen: not a version 3 query" in out.getvalue()
    assert "skipped 1: strategy: not version 3" in out.getvalue()

    for _ in range(2):  # idempotent: registering again changes nothing in the store
        recorder = _Store()
        client = SimpleNamespace(close=lambda: None)
        with patch("apps.sigmarail_bridge.core_data._clickhouse_client", return_value=client), \
                patch("sigmarail.screen_store.ScreenStore", return_value=recorder):
            call_command("register_stored_screens", stdout=StringIO())
        got = [(a, h if r.startswith("screen:") else None, r, run) for a, h, r, run in recorder.calls]
        assert got == expected
        assert recorder.calls[1][1] == recorder.calls[2][1], "the strategy and its run share one mask"
