"""ADR 0107 rule 6: the backend serves the Spec's expression text, read-only and tenant-checked (#1094).

Each test sends the MCP operation's own GraphQL, so the served tool and the field are checked together.
"""

from pathlib import Path

import pytest
from graphql_relay import to_global_id
from rest_framework.test import APIClient

from .v3_examples import example

pytestmark = pytest.mark.django_db

OPERATIONS = Path(__file__).resolve().parents[4] / "mcp-server" / "operations"

PARSE_FALLBACK = """
  query ParseSigmaRailExpression($tenantId: ID!, $text: String!, $site: String!, $document: GenericScalar!) {
    sigmarailExpressionParse(tenantId: $tenantId, text: $text, site: $site, document: $document)
  }
"""
COMPLETE_QUERY = """
  query CompleteSigmaRailExpression(
    $tenantId: ID!, $text: String!, $caret: Int!, $site: String!, $document: GenericScalar!
  ) {
    sigmarailExpressionComplete(tenantId: $tenantId, text: $text, caret: $caret, site: $site, document: $document)
  }
"""
PRINT_FALLBACK = """
  query PrintSigmaRailExpression($tenantId: ID!, $expression: GenericScalar!) {
    sigmarailExpressionPrint(tenantId: $tenantId, expression: $expression)
  }
"""


def _operation(name: str, fallback: str) -> str:
    path = OPERATIONS / name
    return path.read_text() if path.is_file() else fallback


def _post(tenant, query: str, variables: dict, user=None) -> dict:
    client = APIClient()
    if user is not None:
        client.force_authenticate(user=user)
    response = client.post(
        "/api/graphql/",
        {"query": query, "variables": {"tenantId": to_global_id("TenantType", tenant.id), **variables}},
        format="json",
    )
    assert response.status_code == 200
    return response.json()


@pytest.fixture
def member(user, tenant, tenant_membership_factory):
    tenant_membership_factory(user=user, tenant=tenant)
    return user


def _parse(tenant, user, text: str, site: str, document: dict) -> dict:
    body = _post(
        tenant,
        _operation("parse-sigmarail-expression.graphql", PARSE_FALLBACK),
        {"text": text, "site": site, "document": document},
        user,
    )
    assert "errors" not in body, body
    return body["data"]["sigmarailExpressionParse"]


def _print(tenant, user, expression) -> dict:
    body = _post(
        tenant, _operation("print-sigmarail-expression.graphql", PRINT_FALLBACK), {"expression": expression}, user
    )
    assert "errors" not in body, body
    return body["data"]["sigmarailExpressionPrint"]


def test_parse_returns_the_stored_tree_and_its_type(member, tenant):
    answer = _parse(
        tenant, member, "px.close > 20 and px.rs_rating >= 80", "universe.query.where", example("spy-buy-and-hold")
    )
    assert answer == {
        "tree": {
            "type": "all",
            "items": [
                {
                    "type": "gt",
                    "left": {"type": "ref", "ns": "row", "field": "close"},
                    "right": {"type": "lit", "value": 20},
                },
                {
                    "type": "gte",
                    "left": {"type": "ref", "ns": "row", "field": "rs_rating"},
                    "right": {"type": "lit", "value": 80},
                },
            ],
        },
        "result_type": "bool",
        "diagnostics": [],
        # The sentence the strategy's rows show, with each field's served title.
        "sentence": "Close, split-adjusted (price) is above 20 and Relative strength rating (percentile 0-100) is at least 80",
    }


def test_a_condition_checks_on_a_draft_whose_overflow_choice_is_still_empty(member, tenant):
    # A new strategy before the author picks what happens to money that doesn't fit (#1120 e2e).
    draft = example("spy-buy-and-hold")
    draft["portfolio"]["allocation"]["overflow"] = None
    answer = _parse(tenant, member, "px.close > 20", "universe.query.where", draft)
    assert answer == {
        "tree": {
            "type": "gt",
            "left": {"type": "ref", "ns": "row", "field": "close"},
            "right": {"type": "lit", "value": 20},
        },
        "result_type": "bool",
        "diagnostics": [],
        "sentence": "Close, split-adjusted (price) is above 20",
    }


def test_text_that_does_not_read_gives_no_tree_and_a_spanned_diagnostic(member, tenant):
    # "px.close > " is 11 characters; the missing operand is at its end.
    answer = _parse(tenant, member, "px.close > ", "universe.query.where", example("spy-buy-and-hold"))
    assert answer == {
        "tree": None,
        "result_type": None,
        "diagnostics": [
            {
                "code": "incomplete",
                "path": "$",
                "message": "The expression ends before it is complete. Finish it, or remove the last operator.",
                "span": [11, 11],
            }
        ],
        "sentence": None,
    }


def test_a_check_diagnostic_carries_the_span_of_the_node_it_names(member, tenant):
    # "foo.bar" sits at characters 11 to 18 of "px.close > foo.bar".
    answer = _parse(tenant, member, "px.close > foo.bar", "universe.query.where", example("spy-buy-and-hold"))
    assert answer["tree"] == {
        "type": "gt",
        "left": {"type": "ref", "ns": "row", "field": "close"},
        "right": {"type": "ref", "ns": "foo", "field": "bar"},
    }
    assert answer["result_type"] is None
    # A text with diagnostics has no sentence: it is not yet a condition the strategy could hold.
    assert answer["sentence"] is None
    assert answer["diagnostics"] == [
        {
            "code": "namespace_not_allowed",
            "path": "universe.query.where.right",
            "message": "namespace 'foo' is not available here",
            "span": [11, 18],
        }
    ]


def test_a_rule_condition_is_checked_with_its_slot(member, tenant):
    document = example("pullback-in-uptrend")
    answer = _parse(tenant, member, "pos.return <= -0.08", "risk.rules[0].when", document)
    assert answer == {
        "tree": {
            "type": "lte",
            "left": {"type": "ref", "ns": "pos", "field": "return"},
            "right": {"type": "lit", "value": -0.08},
        },
        "result_type": "bool",
        "diagnostics": [],
        "sentence": "Return since entry is at most -0.08",
    }
    # The same text in the Universe query reads a namespace that place does not have.
    where = _parse(tenant, member, "pos.return <= -0.08", "universe.query.where", document)
    assert where["diagnostics"] == [
        {
            "code": "namespace_not_allowed",
            "path": "universe.query.where.left",
            "message": "namespace 'pos' is not available here",
            "span": [0, 10],
        }
    ]


def test_a_place_the_document_lacks_is_refused_with_a_reason(member, tenant):
    answer = _parse(tenant, member, "px.close > 5", "alpha.rules[99].when", example("spy-buy-and-hold"))
    assert answer == {
        "tree": None,
        "result_type": None,
        "diagnostics": [
            {
                "code": "unknown_site",
                "path": "$",
                "message": "This strategy has no expression at that place, so the text was not checked. "
                "Name a place the strategy has, written as the tool's description shows.",
                "span": None,
            }
        ],
        "sentence": None,
    }


def test_parse_needs_a_document_object(member, tenant):
    body = _post(
        tenant,
        _operation("parse-sigmarail-expression.graphql", PARSE_FALLBACK),
        {"text": "px.close > 5", "site": "universe.query.where", "document": [1]},
        member,
    )
    # The refusal every SigmaRail field gives a non-object JSON argument, as served.
    assert [e["message"] for e in body["errors"]] == [
        "[ErrorDetail(string='document must be a JSON object.', code='invalid')]"
    ]
    assert body["data"]["sigmarailExpressionParse"] is None


def test_print_writes_the_stored_condition_as_text(member, tenant):
    where = example("spy-buy-and-hold")["universe"]["query"]["where"]
    assert where == {
        "type": "eq",
        "left": {"type": "ref", "ns": "row", "field": "ticker"},
        "right": {"type": "lit", "value": "SPY"},
    }
    assert _print(tenant, member, where) == {"writable": True, "text": 'px.ticker == "SPY"', "reason": None}


def test_print_keeps_an_expression_with_no_text_form_read_only(member, tenant):
    assert _print(tenant, member, {"type": "no_such_node"}) == {
        "writable": False,
        "text": None,
        "reason": "This value is not a valid expression, so it opens read-only.",
    }


@pytest.mark.parametrize("signed_in", [False, True], ids=["signed out", "not a member"])
def test_every_field_needs_tenant_membership(user, tenant, signed_in):
    who = user if signed_in else None
    parse = _post(
        tenant,
        PARSE_FALLBACK,
        {"text": "px.close > 5", "site": "universe.query.where", "document": example("spy-buy-and-hold")},
        who,
    )
    printed = _post(tenant, PRINT_FALLBACK, {"expression": {"type": "lit", "value": 5}}, who)
    complete = _post(
        tenant,
        COMPLETE_QUERY,
        {"text": "px.c", "caret": 4, "site": "universe.query.where", "document": example("spy-buy-and-hold")},
        who,
    )
    assert parse["errors"] and parse["data"]["sigmarailExpressionParse"] is None
    assert printed["errors"] and printed["data"]["sigmarailExpressionPrint"] is None
    assert complete["errors"] and complete["data"]["sigmarailExpressionComplete"] is None


def _complete(tenant, user, text: str, caret: int, site: str, document: dict) -> dict:
    body = _post(tenant, COMPLETE_QUERY, {"text": text, "caret": caret, "site": site, "document": document}, user)
    assert "errors" not in body, body
    return body["data"]["sigmarailExpressionComplete"]


def test_complete_offers_the_names_for_the_word_with_their_spelling(member, tenant):
    # "adv2" is characters 18 to 22 of "px.close > 20 and adv2"; the field is spelled with its table.
    answer = _complete(tenant, member, "px.close > 20 and adv2", 22, "universe.query.where", example("spy-buy-and-hold"))
    assert answer["word"] == [18, 22]
    assert [(s["text"], s["ns"], s["name"], s["title"]) for s in answer["suggestions"]] == [
        ("px.adv20_dollar", "row", "adv20_dollar", "Average daily dollar volume, 20 sessions (USD)"),
    ]
    assert answer["suggestions"][0]["meaning"]


def test_complete_offers_nothing_inside_a_quoted_value(member, tenant):
    answer = _complete(tenant, member, 'px.ticker == "SP', 16, "universe.query.where", example("spy-buy-and-hold"))
    assert answer == {"word": None, "suggestions": []}


def test_complete_at_a_place_the_document_lacks_offers_nothing(member, tenant):
    answer = _complete(tenant, member, "px.c", 4, "universe.nowhere", example("spy-buy-and-hold"))
    assert answer == {"word": None, "suggestions": []}
