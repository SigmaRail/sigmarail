"""The sell rule a strategy begun from a screen starts with, run through the v3 runtime (#431).

Studio says of this rule: "Sell when the stock has left the Universe, or its RS rating is
below 70. A day with no RS rating never sells it." The rule is read from the fixture that
Studio's own test holds its builder to, so the tree run here is the tree Studio stores.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from sigmarail_spec.lang.query import Query
from tests.test_v3_examples_runtime import days, example, matched, run

FIXTURE = json.loads((Path(__file__).parent / "fixtures/starting_sell_rule.json").read_text())
ROW = {"type": "ref", "ns": "row"}


def strategy() -> dict[str, Any]:
    """A Universe returning the ticker and RS rating, the starting sell rule, and a rule that buys members."""
    doc = example("etf-momentum-rotation")
    rs = {**ROW, "field": "rs_rating"}
    ticker = {**ROW, "field": "ticker"}
    order = [{"expr": rs, "direction": "desc"}, {"expr": ticker, "direction": "asc"}]
    doc["universe"]["query"]["fields"] = {"ticker": ticker, "rs_rating": rs}
    doc["universe"]["query"]["order_by"] = order
    doc["universe"]["rules"] = [{"id": "u1", "label": "Keep every stock the screen returns",
                                 "when": {"type": "lit", "value": True}, "then": [{"type": "include"}]}]
    doc["alpha"]["rules"][0]["then"][0]["weight"] = {"type": "lit", "value": 1}
    buy = doc["portfolio"]["rules"][1]
    doc["portfolio"]["rules"] = [FIXTURE["rule"], buy]
    doc["portfolio"]["allocation"]["order_by"] = order
    return doc


@pytest.mark.parametrize(("member", "other", "sells"), [
    pytest.param({"rs_rating": 69}, None, True, id="rated-69-in-the-universe"),
    pytest.param(None, {"rs_rating": 85}, True, id="rated-85-out-of-the-universe"),
    pytest.param({"rs_rating": 75}, None, False, id="rated-75-in-the-universe"),
    pytest.param({"rs_rating": 70}, None, False, id="rated-70-in-the-universe"),
    pytest.param(None, None, False, id="no-row-that-day"),
    pytest.param({"rs_rating": None}, None, False, id="in-the-universe-with-no-rs-rating"),
    pytest.param(None, {"rs_rating": None}, False, id="out-of-the-universe-with-no-rs-rating"),
])
def test_starting_sell_rule_sells_as_its_sentence_says(member, other, sells):
    sessions = days(3)
    bars = {d: {"AAA": (50.0, 50.0)} for d in sessions}
    rows = {sessions[0]: [{"ticker": "AAA", "rs_rating": 90}],
            sessions[1]: [{"ticker": "AAA", **member}] if member else []}
    others = {sessions[1]: {"AAA": {"ticker": "AAA", **other}}} if other else {}
    rt, _, log = run(strategy(), sessions, bars, rows, others=others)
    # Bought on the first decision: 0.95 / 3 x $100,000 / $50 = 633 whole shares.
    assert [entry["orders"] for entry in log] == [{"AAA": 633}, {"AAA": -633} if sells else {}]
    assert matched(rt.records[1], "portfolio", "AAA") == (["p1"] if sells else [])


def test_the_column_limit_studio_stops_at_is_the_specs():
    """Studio adds the RS rating column only below this limit; the Spec refuses a query above it."""
    limit = FIXTURE["max_columns"]
    assert limit == 200

    def query(columns: int) -> dict[str, Any]:
        return {"type": "query", "version": 3, "from": "screener",
                "fields": {f"c{i}": {**ROW, "field": "close"} for i in range(columns)}}

    assert len(Query.model_validate(query(limit)).fields) == 200
    with pytest.raises(ValidationError, match="at most 200"):
        Query.model_validate(query(limit + 1))
