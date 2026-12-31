"""The version 3 authoring response the SigmaRail MCP and Studio read (#450, ADR 0025, ADR 0038).

``sigmarail_spec.authoring_v3.v3_authoring`` lists the slots, actions, nodes and fields from the
tables validation uses, with each field's, action's and namespace's title, unit and meaning
(ADR 0082). This adds what an author needs to write a first valid document from it: a minimal
runnable document, an outline of
every position saying whether it takes a literal or an expression and which namespaces an
expression there may read, and the ``irId`` rules for Save. Every namespace list below is the
one ``validate_document`` checks that position with; the tests hold them to it. It also carries
the Spec's decision timeline for each ``schedule.decide`` value (ADR 0101 rule 6).
"""

from __future__ import annotations

import copy
from typing import Any

from sigmarail_spec.authoring_v3 import v3_authoring
from sigmarail_spec.decision_timeline import decision_timeline
from sigmarail_spec.document import DECIDE_VALUES
from sigmarail_spec.lang.query import QUERY_NAMESPACES
from sigmarail_spec.rules import SLOT_RULES, SLOTS

WORKFLOW = [
    "GetSigmaRailStrategyAuthoring",
    "ValidateSigmaRailStrategy",
    "SaveSigmaRailStrategy (or EditSigmaRailStrategy on a saved strategy, after GetSigmaRailSavedStrategy)",
    "SubmitSigmaRailBacktest",
    "GetSigmaRailBacktestJob",
    "GetSigmaRailBacktestReport and GetSigmaRailRunFacts",
    "CompareSigmaRailBacktests",
]

#: Where the ready-made methods are, for an author who would rather not write a slot's rules.
METHODS = (
    "To fill a slot from a ready-made method, read GetSigmaRailStrategyMethods and insert it with "
    "EditSigmaRailStrategy."
)

#: How a change to a strategy is shown before it is saved (#1480).
TRY_FIRST = (
    "Before you save a change, try it with TrySigmaRailStrategyEdit, show the person what would change, and tell "
    "them that nothing is saved until they ask."
)

#: Expression positions outside rules, with the namespaces ``validate_document`` allows there.
QUERY_POSITION_NAMESPACES = sorted(QUERY_NAMESPACES)
ALLOCATION_LIMIT_NAMESPACES = ["def", "param"]
ALLOCATION_ORDER_NAMESPACES = ["def", "param", "row"]

#: The smallest runnable document: hold SPY. ValidateSigmaRailStrategy returns no diagnostics for it.
MINIMAL_DOCUMENT: dict[str, Any] = {
    "kind": "sigmarail.strategy",
    "version": 3,
    "name": "Hold SPY above its 200-day average",
    "params": {"weight": {"type": "number", "value": 0.95, "min": 0.1, "max": 1.0}},
    "defs": {},
    "schedule": {"decide": "at_close"},
    "universe": {
        "query": {
            "type": "query",
            "version": 3,
            "from": "screener",
            "fields": {
                "ticker": {"type": "ref", "ns": "row", "field": "ticker"},
                "close": {"type": "ref", "ns": "row", "field": "close"},
                "sma200d": {"type": "ref", "ns": "row", "field": "sma200d"},
            },
            "where": {"type": "eq", "left": {"type": "ref", "ns": "row", "field": "ticker"},
                      "right": {"type": "lit", "value": "SPY"}},
            "order_by": [{"expr": {"type": "ref", "ns": "row", "field": "ticker"}, "direction": "asc"}],
            "limit": {"type": "lit", "value": 1},
        },
        "rules": [{"id": "u1", "label": "Keep every query row", "when": {"type": "lit", "value": True},
                   "then": [{"type": "include"}]}],
    },
    "alpha": {
        "rules": [{
            "id": "a1",
            "label": "Long while above the 200-day average",
            "when": {"type": "gt", "left": {"type": "ref", "ns": "row", "field": "close"},
                     "right": {"type": "ref", "ns": "row", "field": "sma200d"}},
            "then": [{"type": "insight", "direction": "up", "period_days": {"type": "lit", "value": 1}}],
        }],
    },
    "portfolio": {
        "rules": [
            {"id": "p1", "label": "Buy on an up insight",
             "when": {"type": "eq", "left": {"type": "ref", "ns": "cand", "field": "direction"},
                      "right": {"type": "lit", "value": "up"}},
             "then": [{"type": "target_weight", "weight": {"type": "ref", "ns": "param", "field": "weight"}}]},
        ],
        "allocation": {
            "order_by": [{"expr": {"type": "ref", "ns": "row", "field": "ticker"}, "direction": "asc"}],
            "max_positions": {"type": "lit", "value": 1},
            "max_weight": {"type": "ref", "ns": "param", "field": "weight"},
            "max_exposure": {"type": "lit", "value": 1},
            "cash_buffer": {"type": "lit", "value": 0},
            "overflow": "skip",
        },
    },
    "risk": {"mode": "none"},
    "execution": {
        "rules": [{"id": "e1", "label": "Market order at the close", "when": {"type": "lit", "value": True},
                   "then": [{"type": "order", "order_type": "market", "session": "close"}]}],
    },
}


def _slot_outline() -> dict[str, Any]:
    return {
        slot: {
            "namespaces": sorted(SLOT_RULES[slot].namespaces),
            "actions": sorted(SLOT_RULES[slot].actions),
        }
        for slot in SLOTS
    }


def guide() -> dict[str, Any]:
    """How to write a first valid version 3 document; plain data, derived from the Spec where it can be."""
    return {
        "workflow": WORKFLOW,
        "methods": METHODS,
        "trying": TRY_FIRST,
        "expressions": (
            "Every position marked expr takes an expression node object, never a bare value: write a number as "
            "{type: lit, value: 50} and a field as {type: ref, ns: <namespace>, field: <name>}. The nodes list "
            "gives every node type and its inputs. Positions marked literal take plain JSON values."
        ),
        "namespaces": {
            "row": ("In universe.query, the screener's fields (the fields entries with ns row, except "
                    "in_universe). Everywhere else (rules in every slot, portfolio.allocation.order_by), only the "
                    "names universe.query.fields returns, plus row.in_universe: add a screener field to "
                    "universe.query.fields before a rule reads it."),
            "param": "The document's own params, by name.",
            "def": "The document's own defs, by name; a def is inlined where it is used, so it may read only "
                   "the namespaces of that position.",
            "pos": "The symbol's open position (fields with ns pos).",
            "sym": "The symbol's history in this run (fields with ns sym).",
            "order": "The symbol's working order (fields with ns order); order.side is known only in execution.",
            "acct": "The account (fields with ns acct).",
            "cand": "The candidate's latest Alpha insight, for Portfolio rules (fields with ns cand).",
            "grp": "grp.<by>_positions and grp.<by>_weight for each portfolio.allocation.groups entry whose by "
                   "is a string field of the query.",
            "mkt": "Market context (fields with ns mkt).",
            "regime": "regime.score and regime.on, only when the document declares a regime block.",
        },
        "outline": {
            "kind": {"literal": "sigmarail.strategy"},
            "version": {"literal": 3},
            "name": {"literal": "string, 1 to 200 characters"},
            "params": {"literal": "{<name>: {type: number|bool|string, value, min?, max?}}; {} for none. "
                                  "Read as {type: ref, ns: param, field: <name>}."},
            "defs": {"expr": "{<name>: expression}; {} for none. Read as {type: ref, ns: def, field: <name>}."},
            "schedule": {"literal": "{decide: at_close} (Trade at the close: decide on the session's close; "
                                    "a market order at the close fills at it) or {decide: before_open, minutes: 30} "
                                    "(Trade at the open: decide on the prior close; market orders fill at the open)"},
            "universe.query": {
                "literal": "{type: query, version: 3, from: screener, fields, where?, order_by?, limit?}",
                "fields": {"expr": "{<name>: expression}, 1 to 200 entries, each name lowercase letters, digits "
                                   "and _, starting with a letter, at most 63 characters; must include "
                                   "ticker: {type: ref, ns: row, field: ticker}. These names are the row fields "
                                   "later slots read.", "namespaces": QUERY_POSITION_NAMESPACES},
                "where": {"expr": "true/false; no rank", "namespaces": QUERY_POSITION_NAMESPACES},
                "order_by": {"literal": "[{expr, direction: asc|desc}], at most 20",
                             "expr": "each key's expr", "namespaces": QUERY_POSITION_NAMESPACES},
                "limit": {"expr": "a whole row count: a literal such as {type: lit, value: 50}, or the whole limit "
                                  "as one bare {type: ref, ns: param, field: <name>} whose param is a number with "
                                  "whole value, min and max, min at least 0; never an expression of a param",
                          "namespaces": ["def", "param"]},
            },
            "rules": {
                "literal": "every slot's rules: [{id, label, when, then, priority?, once?}]; at least one rule in "
                           "universe, alpha, portfolio and execution",
                "when": {"expr": "true/false; only exactly true matches"},
                "priority": {"literal": "integer, default 0; a slot runs its rules highest priority first, then in "
                                        "list order"},
                "then": {"literal": "[action, ...]; each action's expr inputs take expressions"},
                "namespaces": "the slot's namespaces, below; the same for when and every action input",
            },
            "slots": _slot_outline(),
            "portfolio.allocation": {
                "literal": "{order_by, max_positions, max_weight, max_exposure, cash_buffer, overflow: skip|scale, "
                           "groups?}",
                "order_by": {"literal": "[{expr, direction: asc|desc}]", "expr": "each key's expr",
                             "namespaces": ALLOCATION_ORDER_NAMESPACES},
                "max_positions, max_weight, max_exposure, cash_buffer": {
                    "expr": "a number", "namespaces": ALLOCATION_LIMIT_NAMESPACES},
                "groups": {"literal": "optional, at least one: [{by: a string field of the query, max_positions, "
                                      "max_weight, overflow: skip|clip}]",
                           "expr": "max_positions and max_weight", "namespaces": ALLOCATION_LIMIT_NAMESPACES},
            },
            "risk": {"literal": "{mode: none} for no risk rules, or {rules: [...]}"},
            "regime": {"literal": "optional: {weights: {<mkt field name>: number}, threshold, confirm_on, "
                                  "confirm_off, missing: block|allow}"},
        },
        "minimal_document": copy.deepcopy(MINIMAL_DOCUMENT),
        "save": {
            "irId": ("Your choice of ID: 1 to 255 characters after trimming, with no slash. It names one strategy "
                     "across every tenant. Saving a new irId creates the strategy; saving again with the same irId "
                     "and the ir_content_hash you read as expectedHash writes its next revision, so keep the irId "
                     "for every revision. An irId another tenant uses can't be saved, and neither can a shared strategy or "
                     "a stored schema 2 one: save a copy under a new irId."),
            "title": "required, not empty",
        },
    }


def strategy_authoring() -> dict[str, Any]:
    """The Spec's authoring metadata with the guide and each decide value's timeline added."""
    data = v3_authoring()
    data["guide"] = guide()
    data["decision_timeline"] = {decide: decision_timeline(decide) for decide in DECIDE_VALUES}
    return data


__all__ = ["MINIMAL_DOCUMENT", "guide", "strategy_authoring"]
