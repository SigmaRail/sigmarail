"""ADR 0054 rule 5: one GraphQL field serves the method catalog, Apollo MCP serves it as a tool, and
``insert_method`` inserts a method through the edit mutation (#683)."""

import json
from pathlib import Path

import pytest

from apps.sigmarail_bridge import authoring_guide
from apps.sigmarail_bridge.models import WorkspaceStrategyReference

from .test_strategy_examples import _operation, _run
from .v3_examples import example

pytestmark = pytest.mark.django_db

PACKAGES = Path(__file__).resolve().parents[4]
FILES = PACKAGES / "sigmarail-spec" / "methods"
ALL = [
    "breakeven_stop", "close_sizing", "confirmed_breakout", "dd_pause", "ema21_trail", "leaders",
    "market_on_open", "partial_profit", "pivot_buy_stop_limit", "pivot_setup", "pivot_sizing", "regime_gate",
    "sector_cap", "sell_open", "stop_distance", "stop_exit", "time_stop",
]
RISK = ["breakeven_stop", "dd_pause", "ema21_trail", "partial_profit", "stop_distance", "stop_exit", "time_stop"]
TIME_STOP = {
    "id": "time_stop",
    "title": "Time stop",
    "summary": "Sells a position that has not reached a set gain in R after a set number of sessions. "
               "An unknown gain counts as 0 R.",
    "slots": ["risk"],
    "verification": "unverified",
    "sources": [],
    "differs_from_sources": None,
    "requires": [],
    "reads_fields": [],
    "provides_fields": [],
    "params": [
        {"name": "time_stop_r", "max": 2, "min": 0.5, "type": "number", "value": 1},
        {"name": "time_stop_sessions", "max": 30, "min": 10, "type": "number", "value": 15},
    ],
}
TOUCHED_BY_TIME_STOP = [
    "params.time_stop_r", "params.time_stop_sessions", "risk.mode", "risk.order", "risk.rule.time_stop_exit",
]
SENTENCE = (
    "To fill a slot from a ready-made method, read GetSigmaRailStrategyMethods and insert it with "
    "EditSigmaRailStrategy."
)


def _file(method_id):
    if not FILES.is_dir():
        pytest.skip("the Spec package's source is not in this checkout")
    return json.loads((FILES / f"{method_id}.json").read_text(encoding="utf-8"))


def _insert(method_id):
    return {"op": "insert_method", "method": method_id}


@pytest.fixture
def member(user, tenant, tenant_membership_factory):
    tenant_membership_factory(user=user, tenant=tenant)
    return user


def _methods(user, tenant, **variables):
    body = _run(user, tenant, _operation("get-sigmarail-strategy-methods"), **variables)
    assert "errors" not in body, body
    return body["data"]["sigmarailStrategyMethods"]["methods"]


def _refusal(user, tenant, **variables):
    body = _run(user, tenant, _operation("get-sigmarail-strategy-methods"), **variables)
    assert body["data"] == {"sigmarailStrategyMethods": None}
    return [error["extensions"][0]["message"] for error in body["errors"]]


def _saved(user, tenant, document, ir_id="mine"):
    body = _run(user, tenant, _operation("save-sigmarail-strategy"), irId=ir_id, title="Mine",
                pipelineDocument=document)
    return body["data"]["sigmarailSaveStrategy"]["irContentHash"]


def _edit(user, tenant, expected_hash, operations, ir_id="mine"):
    body = _run(user, tenant, _operation("edit-sigmarail-strategy"), irId=ir_id, expectedHash=expected_hash,
                operations=operations)
    assert "errors" not in body, body
    return body["data"]["sigmarailEditStrategy"]


def test_the_list_is_the_catalogs_files_without_their_operations(member, tenant):
    served = _methods(member, tenant)
    assert [row["id"] for row in served] == ALL
    assert next(row for row in served if row["id"] == "time_stop") == TIME_STOP
    copied = ("title", "summary", "slots", "verification", "sources", "differs_from_sources", "requires",
              "reads_fields", "provides_fields")
    for row in served:
        source = _file(row["id"])
        assert {key: row[key] for key in copied} == {key: source[key] for key in copied}, row["id"]
        assert [param["name"] for param in row["params"]] == source["params"], row["id"]
        assert "operations" not in row, row["id"]


def test_a_slot_narrows_the_list_to_the_methods_that_fill_it(member, tenant):
    served = _methods(member, tenant, slot="risk")
    assert [row["id"] for row in served] == RISK
    assert all("operations" not in row for row in served)


def test_naming_ids_returns_those_methods_with_their_operations(member, tenant):
    served = _methods(member, tenant, ids=["time_stop", "dd_pause"])
    assert [row["id"] for row in served] == ["dd_pause", "time_stop"]
    assert [row["operations"] for row in served] == [_file("dd_pause")["operations"], _file("time_stop")["operations"]]
    assert [operation["op"] for operation in served[1]["operations"]] == [
        "set_risk_mode", "set_param", "set_param", "add_rule",
    ]
    assert {key: value for key, value in served[1].items() if key != "operations"} == TIME_STOP


def test_a_slot_and_ids_together_return_the_named_methods_that_fill_the_slot(member, tenant):
    served = _methods(member, tenant, slot="portfolio", ids=["stop_distance", "stop_exit"])
    assert [(row["id"], row["slots"]) for row in served] == [("stop_distance", ["portfolio", "risk"])]
    assert served[0]["operations"] == _file("stop_distance")["operations"]


def test_an_unknown_slot_and_an_unknown_id_are_refused(member, tenant):
    assert _refusal(member, tenant, slot="sizing") == [
        "No slot is named sizing. Use universe, alpha, portfolio, risk or execution."
    ]
    assert _refusal(member, tenant, ids=["time_stop", "trailing_stop"]) == [
        "No method has the id trailing_stop. List the methods to see the ids you can use."
    ]


def test_the_field_needs_tenant_membership(user, tenant):
    body = _run(user, tenant, _operation("get-sigmarail-strategy-methods"))
    refused = _run(user, tenant, "query Q($tenantId: ID!) { sigmarailGlossary(tenantId: $tenantId) }")
    assert body["data"] == {"sigmarailStrategyMethods": None}
    assert [error["message"] for error in body["errors"]] == [error["message"] for error in refused["errors"]]
    assert "You are not a member of this tenant." in body["errors"][0]["message"]


def test_the_edit_tool_inserts_a_method_and_returns_the_new_hash_and_diagnostics(member, tenant):
    first = _saved(member, tenant, example("spy-buy-and-hold"))
    edited = _edit(member, tenant, first, [_insert("time_stop")])

    reference = WorkspaceStrategyReference.objects.get(ir_id="mine")
    assert (edited["ok"], edited["written"], edited["runnable"], edited["diagnostics"]) == (True, True, True, [])
    assert edited["touched"] == TOUCHED_BY_TIME_STOP
    assert edited["irContentHash"] == reference.content_hash != first
    assert list(reference.spec["risk"]) == ["rules"]
    assert [rule["id"] for rule in reference.spec["risk"]["rules"]] == ["time_stop_exit"]
    assert reference.spec["params"]["time_stop_sessions"] == {"max": 30, "min": 10, "type": "number", "value": 15}
    assert [rule["id"] for rule in reference.spec["portfolio"]["rules"]] == ["p1"]


def test_an_insert_against_a_stale_hash_is_a_conflict(member, tenant):
    first = _saved(member, tenant, example("spy-buy-and-hold"))
    current = _edit(member, tenant, first, [_insert("time_stop")])["irContentHash"]
    stored = WorkspaceStrategyReference.objects.get(ir_id="mine").spec
    stale = _edit(member, tenant, first, [_insert("dd_pause")])
    assert stale == {"ok": False, "code": "conflict", "message": stale["message"], "currentHash": current}
    reference = WorkspaceStrategyReference.objects.get(ir_id="mine")
    assert (reference.content_hash, reference.spec) == (current, stored)
    assert sorted(reference.spec["params"]) == ["target", "time_stop_r", "time_stop_sessions"]


def test_a_refused_insert_names_its_place_in_the_batch_and_saves_nothing(member, tenant):
    first = _saved(member, tenant, example("spy-buy-and-hold"))
    refused = _edit(member, tenant, first, [{"op": "set_name", "value": "Renamed"}, _insert("stop_exit")])
    assert refused == {
        "ok": False,
        "code": "invalid_edit",
        "message": '"Exit below the stop (decision time)" was not inserted because it needs "Stop distance: the '
                   'tighter of a percentage and an ATR multiple" first. Insert that method, then this one.',
        "index": 1,
        "reason": "missing_requirement",
    }
    reference = WorkspaceStrategyReference.objects.get(ir_id="mine")
    assert (reference.content_hash, reference.spec) == (first, example("spy-buy-and-hold"))


def test_the_pivot_methods_under_a_query_without_the_pivot_save_but_do_not_run(member, tenant):
    """A field a method reads is not checked at insert (ADR 0054 rule 5): diagnostics name it.

    The query is the catalog's own Universe query with its settings, less the pivot field."""
    from sigmarail_spec.edits import blank_document

    universe = _file("leaders")["operations"]
    query = next(operation for operation in universe if operation["op"] == "set_query")["value"]
    del query["fields"]["pivot_raw"]
    first = _saved(member, tenant, blank_document("Pivots"))
    edited = _edit(member, tenant, first, [
        *(operation for operation in universe if operation["op"] == "set_param"),
        {"op": "set_query", "value": query},
        *(_insert(method) for method in ("stop_distance", "regime_gate", "pivot_sizing", "pivot_buy_stop_limit")),
    ])

    assert (edited["ok"], edited["written"], edited["runnable"]) == (True, True, False)
    assert edited["irContentHash"] == WorkspaceStrategyReference.objects.get(ir_id="mine").content_hash != first
    missing = [row for row in edited["diagnostics"] if row["code"] == "unknown_field"]
    assert {row["message"] for row in missing} == {"row.pivot_raw does not exist"}
    assert [row["path"] for row in missing] == [
        "portfolio.rules[id=pivot_sizing_enter].then[0].quantity.args[0].right.args[0].left",
        "execution.rules[id=pivot_buy_stop_limit_buy].then[0].limit.left",
        "execution.rules[id=pivot_buy_stop_limit_buy].then[0].stop",
        "execution.rules[id=pivot_buy_stop_limit_buy].then[0].attach_stop.left",
        "execution.rules[id=pivot_buy_stop_limit_buy].then[0].attach_stop.right.args[0].left",
    ]


def test_the_authoring_tool_the_guide_and_the_server_instructions_name_the_methods_tool():
    assert authoring_guide.guide()["methods"] == SENTENCE
    assert SENTENCE in _operation("get-sigmarail-strategy-authoring")
    assert SENTENCE in (PACKAGES / "mcp-server" / "docker-entrypoint.sh").read_text(encoding="utf-8")
